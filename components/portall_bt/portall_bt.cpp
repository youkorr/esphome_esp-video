// SPDX-License-Identifier: MIT
// Copyright (c) 2024-2026 youkorr
// Part of Portall: https://github.com/youkorr/esphome_esp-video
#include "portall_bt.h"

#ifdef USE_ESP32

#include "esphome/core/log.h"

#include <cstdio>
#include <cstring>

// CherryUSB comes from Espressif's component registry -- __init__.py writes it
// into idf_component.yml -- so these resolve only in an ESP-IDF build with
// that dependency present. usbh_core.h pulls CherryUSB's own usb_config.h,
// which is where ESP_USB_HS0_BASE and ESP_USB_FS0_BASE are defined, so the
// register addresses are never repeated here.
//
// `transport: idf` swaps it for this component's own layer on ESP-IDF's USB
// Host Library, which answers to the same nine calls so that nothing below
// changes. See idf_usb.h.
#ifdef HCI_USB_IDF
#include "idf_usb.h"
#else
#include "usbh_core.h"
#endif

// Only present when host_stack: bluedroid put CONFIG_BT_ENABLED in the
// sdkconfig. See __init__.py for why that configuration is possible on a chip
// with no Bluetooth of its own.
#ifdef CONFIG_BT_BLUEDROID_ENABLED
#include "esp_bluedroid_hci.h"
#include "esp_bt_device.h"
#include "esp_bt_main.h"
#endif

#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"

#include <atomic>

#include "hci_ledger.h"
#ifdef USE_PORTALL_CARPLAY_WIRE
#include "carplay_uuid_wire.h"
#endif

namespace esphome {
namespace portall_bt {

static const char *const TAG = "portall_bt";

// CherryUSB takes a plain C function pointer and gives no user pointer with
// it, so the instance has to be reachable from a file-scope variable. There is
// one host bus and one component; the schema does not allow a second.
static PortallBT *g_instance = nullptr;

// Milliseconds since boot. It lives up here rather than beside the first
// function that needed it, because setup() reads it too and C++ will not look
// ahead.
static uint32_t now_ms() { return (uint32_t) (xTaskGetTickCount() * portTICK_PERIOD_MS); }

// How long an empty socket is given before it is worth a line. A dongle
// answers in well under a second; ten is generous enough that this can never
// race an enumeration that was going to happen anyway.
static constexpr uint32_t NOTHING_ARRIVED_MS = 10000;

static void usb_event_handler(uint8_t busid, uint8_t hub_index, uint8_t hub_port, uint8_t intf,
                              uint8_t event) {
  (void) busid;
  (void) intf;
  if (g_instance != nullptr) {
    g_instance->on_usb_event(hub_index, hub_port, event);
  }
}

static const char *speed_name(uint8_t speed) {
  switch (speed) {
    case USB_SPEED_LOW:
      return "low";
    case USB_SPEED_FULL:
      return "full";
    case USB_SPEED_HIGH:
      return "high";
    default:
      return "unknown";
  }
}

void PortallBT::setup() {
  g_instance = this;

  // Which register block is which is CherryUSB's to say. The high-speed one is
  // the default because that is where the sockets are: the Tab5's USB-A host
  // port is on it. Note what the port glue does with this choice -- the PHY is
  // configured for high speed on HS0 and full speed otherwise, so a full-speed
  // dongle on the high-speed port has to negotiate down, and that is exactly
  // the case this first firmware exists to test.
  const uintptr_t base = this->high_speed_ ? ESP_USB_HS0_BASE : ESP_USB_FS0_BASE;

  const int err = usbh_initialize(0, base, usb_event_handler);
  if (err != 0) {
    // Not mark_failed(): a board whose host will not start should still boot,
    // say so once, and let everything else on it work. This component is an
    // accessory and must never cost the rest of the firmware.
    ESP_LOGE(TAG, "The USB host would not start on the %s controller (error %d)",
             this->high_speed_ ? "high-speed" : "full-speed", err);
    return;
  }

  this->started_ = true;
  this->host_up_ms_ = now_ms();
  ESP_LOGI(TAG, "USB host running on the %s controller; waiting for a device",
           this->high_speed_ ? "high-speed" : "full-speed");

  this->try_host_stack_();
}

// Half a step on purpose, and the half that can be taken before the glue
// exists. `esp_bluedroid_init()` builds the stack's own structures and talks to
// nothing; `esp_bluedroid_enable()` is where a host reaches for a controller,
// and there is not yet anything for it to reach.
//
// What this is really for is the BUILD. Whether Bluedroid compiles and LINKS
// for an esp32p4 target cannot be read out of a Kconfig -- that file says the
// configuration is selectable, which is a different claim. A link error here
// is not a setback: the undefined symbols are the specification for the glue,
// the host stack naming in the linker's own words exactly what it expects a
// controller to provide.
void PortallBT::try_host_stack_() {
  if (!this->host_stack_) {
    return;
  }
#ifdef CONFIG_BT_BLUEDROID_ENABLED
  // Nothing is started here any more, and the order is the reason.
  // `esp_bluedroid_attach_hci_driver()` has to be called BEFORE
  // `esp_bluedroid_init()` -- Espressif's own header says so -- and the driver
  // cannot be attached until there is a dongle to attach it to. So the whole
  // sequence moved to start_host_stack_(), which runs once the probe has
  // finished with a controller that answers.
  //
  // This line stays because the alternative is silence, and silence is what
  // cost the round trip that proved Bluedroid links: a board built with
  // host_stack: bluedroid said nothing whatever about it.
  ESP_LOGI(TAG, "Bluedroid is wanted; waiting for a dongle to hand it");
#else
  // Belt and braces: the option sets the sdkconfig, so reaching here means the
  // two disagreed, and a silent nothing is exactly what this file keeps having
  // to apologise for.
  ESP_LOGE(TAG, "host_stack: bluedroid was asked for and CONFIG_BT_BLUEDROID_ENABLED is not set");
#endif
}

void PortallBT::on_usb_event(uint8_t hub_index, uint8_t hub_port, uint8_t event) {
  // CONFIGURED rather than CONNECTED: the descriptors are only filled in once
  // the device has been enumerated and a configuration chosen, and the
  // descriptors are the whole point of this firmware.
  if (event != USBH_EVENT_DEVICE_CONFIGURED) {
    return;
  }

  const uint8_t next = (uint8_t) ((this->head_ + 1) % QUEUE);
  if (next == this->tail_) {
    return;  // full: keep what is already waiting to be read
  }
  this->queue_[this->head_].hub_index = hub_index;
  this->queue_[this->head_].hub_port = hub_port;
  this->head_ = next;
}

void PortallBT::loop() {
  while (this->tail_ != this->head_) {
    const Arrival arrival = this->queue_[this->tail_];
    this->tail_ = (uint8_t) ((this->tail_ + 1) % QUEUE);
    this->seen_device_ = true;
    this->report_(arrival.hub_index, arrival.hub_port);
  }
  this->say_if_nothing_arrived_();
  this->transport_tick_();
  // Both live in hid.cpp. Input reports arrive on Bluedroid's task and an
  // ESPHome automation may not run there, so they are queued and fired from
  // here; the reconnection is here rather than in a task of its own because
  // it is one comparison against a clock and a call every few seconds.
  this->drain_reports_();
  this->drain_media_();
  this->sink_step_();
  this->reconnect_tick_();
  // Asked from the loop rather than from feed_audio: esp_a2d_media_ctrl posts
  // to Bluedroid's own task, and the speaker platform's play() can be called
  // from an audio task with no business starting or stopping a stream.
  this->a2dp_idle_tick_();
  this->scan_deadline_tick_();
  this->pair_report_tick_();
}

/* One line, once, when the socket this was pointed at stays empty.
 *
 * A dongle enumerates in well under a second, so ten is not a race -- it is
 * long enough that anything plugged in at boot has already answered. What
 * makes the line worth its space is that the three causes are
 * indistinguishable without it: the wrong controller for this board's socket,
 * a socket whose 5 V rail is off, and a dongle that is simply dead. It names
 * the first because that is the one this component chose and the only one it
 * can offer a remedy for. */
void PortallBT::say_if_nothing_arrived_() {
  if (!this->started_ || this->seen_device_ || this->said_nothing_) {
    return;
  }
  if (now_ms() - this->host_up_ms_ < NOTHING_ARRIVED_MS) {
    return;
  }
  this->said_nothing_ = true;
  ESP_LOGW(TAG,
           "Nothing has enumerated on the %s USB controller in %u seconds. This board may wire its "
           "host socket to the other one -- try `controller: %s` under portall_bt:. If that is no "
           "better, check that the socket's 5 V rail is switched on.",
           this->high_speed_ ? "high-speed" : "full-speed", (unsigned) (NOTHING_ARRIVED_MS / 1000),
           this->high_speed_ ? "full_speed" : "high_speed");
}

// ---------------------------------------------------------------------------
// Just enough HCI to make a dongle say who it is.
//
// CherryUSB has a Bluetooth class driver and it is NOT used here, for a reason
// that is worth writing down: it is switched off for ESP-IDF in CherryUSB's own
// CMakeLists, its class-info registration goes through a linker section and a
// forced symbol, and none of that is reachable from an ESPHome component
// without carrying the file and its build rules. What that driver actually
// does on the wire is small -- commands out on the control endpoint as a class
// request, events in on the interrupt endpoint -- so this does that directly
// against the enumerated port. It is the transport, not a stack: the moment
// this prints a name and an address, the question of which host stack to run
// on top can be answered with measurements instead of guesses.
//
// The transport is the USB Bluetooth class's, not an invention: bmRequestType
// 0x20 (host to device, class, recipient device), bRequest 0, wIndex the
// interface number, and the command sitting in the data stage.

static constexpr uint16_t HCI_RESET = 0x0C03;
static constexpr uint16_t HCI_READ_LOCAL_NAME = 0x0C14;
static constexpr uint16_t HCI_READ_LOCAL_VERSION = 0x1001;
static constexpr uint16_t HCI_READ_BD_ADDR = 0x1009;

// Realtek's own, and the one command that says whether a dongle is running
// its ROM or a patch somebody loaded into it. No parameters; the answer is a
// status and a version byte. Taken from Linux's rtl_read_rom_version() rather
// than from anywhere else, which is also where the two tables below come from.
static constexpr uint16_t HCI_RTL_READ_ROM_VERSION = 0xFC6D;
// Realtek's firmware download. One index byte then up to 252 of patch, and
// the answer is a status and the index echoed back.
static constexpr uint16_t HCI_RTL_DOWNLOAD = 0xFC20;

static constexpr uint16_t HCI_INQUIRY = 0x0401;
static constexpr uint16_t HCI_WRITE_INQUIRY_MODE = 0x0C45;

static constexpr uint8_t HCI_EVENT_INQUIRY_COMPLETE = 0x01;
static constexpr uint8_t HCI_EVENT_INQUIRY_RESULT = 0x02;
static constexpr uint8_t HCI_EVENT_COMMAND_COMPLETE = 0x0E;
static constexpr uint8_t HCI_EVENT_COMMAND_STATUS = 0x0F;
static constexpr uint8_t HCI_EVENT_INQUIRY_RESULT_RSSI = 0x22;
static constexpr uint8_t HCI_EVENT_EXTENDED_INQUIRY_RESULT = 0x2F;

// How long to leave the dongle alone after it enumerates, how many times to
// ask it to reset, and how long between tries. See probe_hci for why these
// exist at all -- the same dongle and the same firmware answered on one run
// and said nothing on the next.
static constexpr uint32_t RESET_SETTLE_MS = 300;

static constexpr uint8_t RESET_ATTEMPTS = 5;
static constexpr uint32_t RESET_RETRY_MS = 400;

// DMA reads and writes these, so they go where CherryUSB puts its own.
// 3 bytes of HCI header and up to 253 of parameters. It was 64, which is
// ample for every command this component sends by hand and four times too
// small for a firmware fragment: Realtek's download carries an index byte and
// 252 of patch. The attributes are the alignment rule this file already paid
// for once -- a buffer handed to the controller lives out of cache and on a
// 64-byte boundary, and a bigger one changes neither.
static USB_NOCACHE_RAM_SECTION USB_MEM_ALIGNX uint8_t g_hci_cmd[256];
static USB_NOCACHE_RAM_SECTION USB_MEM_ALIGNX uint8_t g_hci_evt[260];

// Every read lands HERE first and is copied out, rather than being read
// straight into the middle of the accumulation buffer.
//
// The obvious version -- point the controller at `g_hci_evt + filled` -- was
// written, shipped, and killed the firmware on the second packet:
//
//     ASSERT FAIL [!((uintptr_t)urb->transfer_buffer % CONFIG_USB_ALIGN_SIZE)]
//     urb->setup or urb->transfer_buffer is not aligned 64
//
// The commit that introduced it claimed "every full packet is a multiple of
// the packet size, so the offset stays aligned", which was reasoning from an
// alignment of 4. With the data cache on, this port wants **64**, and this
// endpoint's packets are 16 -- so the second read was 16 bytes past a
// 64-byte boundary and the assert took the whole task down with it, watchdog
// and all. An assumption about someone else's constant, stated as a fact.
//
// One staging buffer, aligned by the same macro the rest of them use, a whole
// cache line wide so an invalidate cannot reach anything else.
static USB_NOCACHE_RAM_SECTION USB_MEM_ALIGNX uint8_t g_hci_pkt[64];

// ONE urb for the event endpoint, reused for every read, and this is not
// tidiness -- it is the whole difference between a dongle that answers and one
// that answers every other time.
//
// CherryUSB keeps an interrupt endpoint's DATA0/DATA1 toggle in the URB:
// usb_hc_dwc2.c starts a transfer with `urb->data_toggle == 0 ? HC_PID_DATA0 :
// HC_PID_DATA1` and writes the new toggle back into the same field when the
// transfer completes. A urb declared on the stack therefore begins every read
// at DATA0, while the device dutifully alternates -- so every second packet
// arrives with the wrong PID, is discarded by the host, and the read ends in a
// NAK or a timeout.
//
// Measured on a Tab5, and the pattern is unmistakable once it is named:
//
//     HCI Reset answered, status 00           <- toggle happened to match
//     Read Local Version: no answer, 137 reads, last error -10 (NAK)
//     address 00:02:72:DC:33:59               <- matched again
//     Read Local Name: no answer, last error -14 (timeout)
//
// One, miss, one, miss. Every class driver in CherryUSB keeps its urbs in its
// own structure for exactly this reason; this one had been stack-allocated.
static struct usbh_urb g_event_urb;

// A NAK IS SILENCE, NOT A LOST FRAME, and treating the two alike is what
// desynchronises this stream.
//
// An interrupt IN endpoint with nothing to report NAKs; the probe measured
// that coming back in about eleven milliseconds, hundreds of times, which is
// the ordinary state of a controller that is not talking. The first version
// of both readers did `filled = 0` on every error, NAKs included -- and that
// does not merely drop the event being read. The packets of that event that
// have NOT arrived yet arrive afterwards and are assembled as a FRESH frame,
// whose second byte is somebody's payload rather than a length. Bluedroid
// then reads a parameter_length out of it and refuses:
//
//     assert failed: read_command_complete_header hci_packet_parser.c
//     (parameter_length >= (parameter_bytes_we_read_here + minimum_bytes_after))
//
// One dropped packet therefore breaks the stream for good rather than for one
// frame. So only a DEVICE error clears what has been read; a refusal or a
// timeout is waited through.
static bool read_failed_for_good(int err) {
  return err == -USB_ERR_NODEV || err == -USB_ERR_NOTCONN || err == -USB_ERR_SHUTDOWN;
}

// HOW LONG A PACKET IS, asked of the packet itself rather than guessed from a
// short read. This is the fault that stopped Bluedroid on its fifth command.
//
// The first version ended an event when a read came back SHORTER than the
// endpoint's packet size, which is how CherryUSB's own driver is written and
// how the probe was proved -- and it is wrong for an event whose length is an
// exact multiple of that size, because there is no short read to wait for. A
// Bluetooth interrupt endpoint is 16 bytes, and of the seven commands
// Bluedroid sends while it starts, exactly ONE answers in exactly 16:
//
//     0x0C03 Reset                          6 bytes, last packet  6
//     0x1001 Read Local Version            13              ...   13
//     0x1002 Read Local Supported Commands 70              ...    6
//     0x1003 Read Local Supported Features 14              ...   14
//     0x1004 Read Local Extended Features  16              ...    0   <-
//     0x1005 Read Buffer Size              13              ...   13
//     0x1009 Read BD Address               12              ...   12
//
// and the panel's log stopped on precisely that one:
//
//     BT_HCI: command_timed_out ... opcode: 0x1004
//
// The reader was still waiting for a packet the controller had no reason to
// send, the next read NAKed, and a NAK throws the part-read frame away. The
// probe never met it because none of its four answers is a multiple of 16 --
// it worked by arithmetic nobody had done.
//
// HCI says how long everything is, in the frame, which is what btusb reads
// instead of counting packets. So do these.
//
// An event: code, parameter length, then that many bytes.
static uint32_t event_length(const uint8_t *event, uint32_t filled) {
  return filled >= 2 ? 2u + (uint32_t) event[1] : 0u;  // 0 = not known yet
}

// ACL: handle and flags, then a little-endian length, then that many bytes.
static uint32_t acl_length(const uint8_t *acl, uint32_t filled) {
  return filled >= 4 ? 4u + (uint32_t) (acl[2] | (acl[3] << 8)) : 0u;
}

static int hci_command(struct usbh_hubport *hport, uint8_t intf, uint16_t opcode,
                       const uint8_t *params, uint8_t len) {
  struct usb_setup_packet *setup = hport->setup;
  setup->bmRequestType = USB_REQUEST_DIR_OUT | USB_REQUEST_CLASS | USB_REQUEST_RECIPIENT_DEVICE;
  setup->bRequest = 0x00;
  setup->wValue = 0;
  setup->wIndex = intf;
  setup->wLength = (uint16_t) (len + 3);

  g_hci_cmd[0] = (uint8_t) (opcode & 0xFF);
  g_hci_cmd[1] = (uint8_t) (opcode >> 8);
  g_hci_cmd[2] = len;
  if (len != 0) {
    memcpy(&g_hci_cmd[3], params, len);
  }
  return usbh_control_transfer(hport, setup, g_hci_cmd);
}

// What the waiting saw, so that a failure can say something. The first version
// of this reported only "nothing came back", which is the shape of message
// this repository keeps having to apologise for: it cost a whole round trip
// to a board to learn what a number would have said on the first run.
struct Waited {
  uint32_t reads;    // how many times the endpoint was asked
  uint32_t events;   // how many of those brought any bytes at all
  int last_error;    // what usbh_submit_urb said the last time it refused
  int last_length;   // and how many bytes the last successful read held
  uint8_t last_code; // the event code of the last thing that arrived
};


// Reads events until one of them is the Command Complete for `opcode`, or the
// patience runs out. A controller answers other things while it settles -- a
// Broadcom emits vendor events of its own after a reset -- so taking the first
// event that arrives and calling it the answer would be wrong about half the
// time.
//
// The budget is a REAL CLOCK, and that is a correction rather than a
// refinement. It used to count attempts and assume each one cost the half
// second it asked for, which is true only when a read times out: a refusal
// comes back in microseconds, so sixteen of those spent a three-second
// allowance instantly and the caller reported silence after no wait at all.
// Measured on a Tab5 -- the command went out and the failure was logged in the
// same second.
// Reads ONE complete event into g_hci_evt, whatever it is, or gives up.
//
// ONE PACKET PER READ, and the event reassembled from them. Asking for the
// whole buffer at once works for the short events and fails for the long ones:
// Read Local Name answers with 255 bytes, which on a 16-byte endpoint is
// seventeen packets in a single periodic transfer, and that came back -14
// (timeout) on a Tab5 five times running while Reset, Read Local Version and
// Read BD Address -- all under 16 bytes -- answered at once.
//
// Reading a packet at a time is also what both references do: CherryUSB's own
// driver fills its urb with `ep_mps` and accumulates until a short packet, and
// Linux's btusb reads wMaxPacketSize and reassembles in hci_recv_fragment. A
// short packet ends the event.
static int hci_next_event(struct usbh_hubport *hport, struct usb_endpoint_descriptor *ep,
                          uint32_t patience_ms, Waited *saw) {
  struct usbh_urb &urb = g_event_urb;
  const uint32_t started = now_ms();

  uint32_t mps = USB_GET_MAXPACKETSIZE(ep->wMaxPacketSize);
  if (mps == 0 || mps > sizeof(g_hci_pkt)) {
    // A Bluetooth interrupt endpoint is 16 bytes and the staging buffer is 64,
    // so this cannot happen on a dongle -- but a descriptor is the device's
    // word, and believing it over our own array is how a stack walks off the
    // end of one.
    ESP_LOGE(TAG, "endpoint %02x says its packets are %u bytes, which will not fit",
             ep->bEndpointAddress, (unsigned) mps);
    return -1;
  }
  uint32_t filled = 0;

  while (now_ms() - started < patience_ms) {
    usbh_int_urb_fill(&urb, hport, ep, g_hci_pkt, mps, 500, nullptr, nullptr);
    const int err = usbh_submit_urb(&urb);
    saw->reads++;
    if (err < 0) {
      saw->last_error = err;
      if (read_failed_for_good(err)) {
        return -1;  // it was unplugged; there is nothing to be patient about
      }
      // What has been read is KEPT. See read_failed_for_good() above for what
      // clearing it here costs -- and note that the probe got away with it
      // only because nothing else was running to interrupt a long event.
      // Only for a refusal, and only 10 ms: a read that really waited has
      // already spent its time, while a refusal that returns at once would
      // otherwise spin a core for the whole patience.
      vTaskDelay(pdMS_TO_TICKS(10));
      continue;
    }
    if (urb.actual_length <= 0) {
      continue;  // an empty read is silence, not an answer to discard
    }

    uint32_t take = (uint32_t) urb.actual_length;
    if (filled + take > sizeof(g_hci_evt)) {
      take = (uint32_t) sizeof(g_hci_evt) - filled;
    }
    memcpy(&g_hci_evt[filled], g_hci_pkt, take);
    filled += take;

    // The event's own length field, never the shape of the read. See
    // event_length() above for what counting packets cost.
    const uint32_t want = event_length(g_hci_evt, filled);
    if (want == 0 || filled < want) {
      continue;  // the header has not arrived yet, or the event has not
    }

    saw->events++;
    saw->last_length = (int) want;
    saw->last_code = g_hci_evt[0];
    return (int) want;
  }
  return -1;
}

// Reads until one of them is the Command Complete for `opcode`, or the
// patience runs out. A controller answers other things while it settles -- a
// Broadcom emits vendor events of its own after a reset -- so taking the first
// event that arrives and calling it the answer would be wrong about half the
// time.
static int hci_await(struct usbh_hubport *hport, struct usb_endpoint_descriptor *ep,
                     uint16_t opcode, uint32_t patience_ms, Waited *saw) {
  const uint32_t started = now_ms();

  *saw = Waited{};
  while (now_ms() - started < patience_ms) {
    const int length = hci_next_event(hport, ep, patience_ms - (now_ms() - started), saw);
    if (length < 0) {
      return -1;
    }
    if (length < 6 || g_hci_evt[0] != HCI_EVENT_COMMAND_COMPLETE) {
      continue;
    }
    const uint16_t answered = (uint16_t) (g_hci_evt[3] | (g_hci_evt[4] << 8));
    if (answered == opcode) {
      return length;
    }
  }
  return -1;
}

// One command and its answer, and NEVER silent about either.
//
// The first version logged only when a read succeeded, so a dongle that
// answered Reset and then stopped produced a log that simply ended, and it
// cost a round trip to a board to notice. That is the second time in this
// file that a quiet failure has cost a round trip; there is no third path
// out of this function that says nothing.
/* What "HCI version 6" means, which is the half of that line a reader wants.
 *
 * These are the Core Specification's own assigned numbers for the LMP/PAL
 * version field, and they are what decides whether a dongle is a Bluetooth 4
 * or a Bluetooth 5 part -- not the box it came in. A panel that reported
 * "LMP version 6" was being asked to prove it was modern enough for a
 * telephone, and nobody reading that line could tell. */
static const char *bluetooth_release(uint8_t lmp) {
  static const char *const NAMES[] = {"1.0b", "1.1", "1.2", "2.0 + EDR", "2.1 + EDR",
                                      "3.0 + HS", "4.0", "4.1", "4.2", "5.0",
                                      "5.1", "5.2", "5.3", "5.4", "6.0", "6.1"};
  return lmp < (sizeof(NAMES) / sizeof(NAMES[0])) ? NAMES[lmp] : nullptr;
}

/* The makers that actually turn up on a USB dongle, from the Bluetooth SIG's
 * own company identifiers. 15 is the number the first dongle this project ever
 * enumerated reported, and it read as a bare "manufacturer 15" for months. */
static const char *maker_name(uint16_t id) {
  switch (id) {
    case 2: return "Intel";
    case 10: return "Qualcomm/CSR";
    case 13: return "Texas Instruments";
    case 15: return "Broadcom";
    case 70: return "MediaTek";
    case 93: return "Realtek";
    case 741: return "Espressif";
    default: return nullptr;
  }
}

/* Realtek's USB parts, by the three numbers Read Local Version answers with.
 *
 * Extracted from ic_id_table in Linux's drivers/bluetooth/btrtl.c rather than
 * typed, because the point of it is precise: these are the values a chip
 * reports while it is running its ROM, which is exactly how that driver
 * decides which patch to load. So a dongle answering one of these has NOT had
 * a firmware loaded into it -- after a download the version it reports is the
 * firmware's own and matches nothing here. */
struct RealtekPart {
  uint16_t lmp_subver;
  uint16_t hci_rev;
  uint8_t hci_ver;
  const char *name;
};
static const RealtekPart REALTEK_ROM[] = {
    {0x1200, 0x000B, 6, "RTL8723AU"},  {0x8723, 0x000B, 6, "RTL8723BU"},
    {0x8723, 0x000D, 8, "RTL8723DU"},  {0x8821, 0x000A, 6, "RTL8821AU"},
    {0x8821, 0x000C, 8, "RTL8821CU"},  {0x8761, 0x000A, 6, "RTL8761AU"},
    {0x8761, 0x000B, 10, "RTL8761BU"}, {0x8822, 0x000C, 10, "RTL8822CU"},
    {0x8822, 0x000B, 7, "RTL8822BU"},  {0x8852, 0x000A, 11, "RTL8852AU"},
    {0x8852, 0x000B, 11, "RTL8852BU"}, {0x8852, 0x000C, 12, "RTL8852CU"},
    {0x8851, 0x000B, 12, "RTL8851BU"}, {0x8922, 0x000A, 12, "RTL8922AU"},
    {0x8852, 0x0087, 12, "RTL8852BTU"},
};

static const char *realtek_rom_part(uint16_t lmp_subver, uint16_t hci_rev, uint8_t hci_ver) {
  for (const RealtekPart &part : REALTEK_ROM) {
    if (part.lmp_subver == lmp_subver && part.hci_rev == hci_rev && part.hci_ver == hci_ver)
      return part.name;
  }
  return nullptr;
}

static int hci_ask(struct usbh_hubport *hport, uint8_t intf,
                   struct usb_endpoint_descriptor *events, uint16_t opcode, const char *what,
                   uint32_t patience_ms, const uint8_t *params = nullptr, uint8_t plen = 0) {
  Waited saw;

  const int sent = hci_command(hport, intf, opcode, params, plen);
  if (sent < 0) {
    // -3 is USB_ERR_NODEV: somebody pulled the dongle out. Worth naming,
    // because five identical lines saying a command would not go out read like
    // a fault in the dongle rather than an empty socket.
    ESP_LOGW(TAG, "  %s (%04x) would not go out (%d)%s", what, opcode, sent,
             sent == -USB_ERR_NODEV ? " -- the dongle is no longer there" : "");
    return -1;
  }

  const int len = hci_await(hport, events, opcode, patience_ms, &saw);
  if (len < 0) {
    // `sent` is in here because "the command went out" was an inference from
    // a non-negative return, and an inference is what this file keeps having
    // to correct. -10 in `last error` is USB_ERR_NAK, which is the endpoint
    // saying it has nothing -- a controller that never answered rather than a
    // transfer that failed.
    ESP_LOGW(TAG,
             "  %s (%04x): no answer -- control said %d, then %u reads, %u with bytes, "
             "last error %d, last length %d, last event %02x",
             what, opcode, sent, (unsigned) saw.reads, (unsigned) saw.events, saw.last_error,
             saw.last_length, saw.last_code);
    return -1;
  }

  if (g_hci_evt[5] != 0x00) {
    // A controller that answers and refuses is a different animal from one
    // that says nothing, and the status byte is the whole difference.
    ESP_LOGW(TAG, "  %s (%04x) answered but refused, status %02x", what, opcode, g_hci_evt[5]);
    return -1;
  }
  return len;
}

/* Realtek's firmware download, which is what turns a dongle that answers HCI
 * into one that does anything on the air.
 *
 * A panel reported both its devices sitting beside it and neither connecting:
 * an inquiry that heard nothing and `hcif conn complete ... st 0x4`, Page
 * Timeout, on an address that had worked minutes earlier on a Broadcom. Same
 * panel, same firmware, same room -- the dongle was the only thing that
 * changed. That is the shape of a Realtek running its ROM: the HCI interface
 * is implemented there, so everything up to and including Bluedroid's whole
 * startup succeeds, and then nothing reaches the radio.
 *
 * `RTL_FRAG_LEN` and the index rule are transcribed from
 * rtl_download_firmware() in Linux's drivers/bluetooth/btrtl.c, including the
 * two details nobody would invent: the index counts 0, 1 ... 0x7f and then
 * wraps to 1 rather than to 0, and the LAST fragment carries 0x80 in that
 * byte and a length of `total % 252` -- which is zero when the image divides
 * exactly, and is sent anyway because that is what the controller is waiting
 * for.
 *
 * What is NOT here is the parsing. The file is a header, a metadata table, a
 * backwards walk for a project id and a four-byte version splice, and every
 * one of those is somewhere to be silently wrong; `tools/rtlfw.py` does it
 * where it can be run against the real file, and this is handed the bytes. */
static constexpr uint8_t RTL_FRAG_LEN = 252;

/* Which index byte the i-th fragment carries.
 *
 * Linux writes this as a running counter: `index = j++; if (index == 0x7f) j =
 * 1;`. So the value 0x7f IS used, and the reset lands on ONE rather than zero
 * -- zero is only ever the very first fragment. Written here as a function of
 * i instead, because a counter carried through a loop is a place for an
 * off-by-one to hide where nothing can look at it, and a patch sent with the
 * wrong indices is a dongle stuck half-programmed on somebody's panel.
 *
 * The test states the counter form separately and requires the two to agree
 * across a thousand fragments; two formulations of one rule agreeing is a
 * check, where copying the formula into the test would not be. */
uint8_t rtl_fragment_index(uint32_t i) {
  if (i <= 0x7F)
    return (uint8_t) i;
  return (uint8_t) ((i - 0x80) % 0x7F + 1);
}

bool PortallBT::send_realtek_firmware_(struct usbh_hubport *hport, uint8_t intf,
                                       struct usb_endpoint_descriptor *events,
                                       uint8_t rom_version) {
  const uint8_t *image = nullptr;
  uint32_t length = 0;
  for (uint8_t i = 0; i < this->rtl_image_count_; i++) {
    if (this->rtl_images_[i].rom_version == rom_version) {
      image = this->rtl_images_[i].data;
      length = this->rtl_images_[i].length;
      break;
    }
  }
  if (image == nullptr) {
    ESP_LOGW(TAG, "  this controller wants the patch for ROM version %u and the firmware "
                  "given to this build does not carry one. tools/rtlfw.py lists what a "
                  "pair of files covers.", rom_version);
    return false;
  }

  const uint32_t whole = length / RTL_FRAG_LEN + 1;
  ESP_LOGI(TAG, "  loading %u bytes of firmware into it, %u fragments", (unsigned) length,
           (unsigned) whole);

  uint32_t at = 0;
  for (uint32_t i = 0; i < whole; i++) {
    uint8_t take = RTL_FRAG_LEN;
    uint8_t mark = rtl_fragment_index(i);
    if (i + 1 == whole) {
      // The last one is marked, and its length is the REMAINDER -- which is
      // zero when the image divides by 252 exactly. Linux sends that empty
      // fragment anyway and so does this: it is the mark rather than the
      // bytes that tells the controller the patch is complete.
      mark |= 0x80;
      take = (uint8_t) (length % RTL_FRAG_LEN);
    }

    uint8_t frame[1 + RTL_FRAG_LEN];
    frame[0] = mark;
    if (take != 0)
      memcpy(&frame[1], &image[at], take);
    at += take;

    // Quiet on the way through: a hundred and twenty lines saying a fragment
    // went out is a log nobody can read, and the one that fails says so.
    const int len = hci_ask(hport, intf, events, HCI_RTL_DOWNLOAD, "Realtek firmware fragment",
                            2000, frame, (uint8_t) (take + 1));
    if (len < 0) {
      ESP_LOGE(TAG, "  fragment %u of %u was refused -- the controller is now part way "
                    "through a patch and should be unplugged and put back",
               (unsigned) (i + 1), (unsigned) whole);
      return false;
    }
  }

  // The proof, and it is the same field the ROM was recognised by: a patched
  // controller reports the firmware's own version and matches no table here.
  if (hci_ask(hport, intf, events, HCI_READ_LOCAL_VERSION, "Read Local Version", 1500) >= 14) {
    const uint16_t hci_rev = (uint16_t) (g_hci_evt[7] | (g_hci_evt[8] << 8));
    const uint16_t lmp_subver = (uint16_t) (g_hci_evt[12] | (g_hci_evt[13] << 8));
    ESP_LOGI(TAG, "  firmware loaded -- it now reports revision %04x subversion %04x",
             hci_rev, lmp_subver);
  }
  return true;
}

// What the task is handed. The PORT is carried, never the hubport pointer: an
// unplug frees that structure, and a pointer taken before the unplug would be
// read after the free. Finding the port again costs nothing and cannot be
// stale.
struct ProbeRequest {
  PortallBT *self;
  uint8_t hub_index;
  uint8_t hub_port;
  uint8_t intf_index;
};

// The task's whole existence is that usbh_submit_urb blocks. ESPHome's loop
// may not block, and CherryUSB's own hub task must not be made to wait on a
// device either.
static void hci_probe_task(void *arg) {
  ProbeRequest *request = (ProbeRequest *) arg;
  request->self->probe_hci(request->hub_index, request->hub_port, request->intf_index);
  delete request;
  vTaskDelete(nullptr);
}

void PortallBT::report_(uint8_t hub_index, uint8_t hub_port) {
  struct usbh_hubport *hport = usbh_find_hubport(0, hub_index, hub_port);
  if (hport == nullptr || !hport->connected) {
    // It was unplugged between the event and this line, which is a race a
    // person can lose by being quick, not a fault.
    ESP_LOGW(TAG, "a device enumerated on hub %u port %u and was gone before it could be read",
             hub_index, hub_port);
    return;
  }

  ESP_LOGI(TAG, "device %u on bus 0: %04x:%04x, %s speed", hport->dev_addr,
           hport->device_desc.idVendor, hport->device_desc.idProduct, speed_name(hport->speed));
  // Printed because it is where a dongle can say what it is without any
  // interface saying so, and because the first version of this looked only at
  // the interfaces and therefore could not explain what it had found.
  ESP_LOGI(TAG, "  device class %02x subclass %02x protocol %02x",
           hport->device_desc.bDeviceClass, hport->device_desc.bDeviceSubClass,
           hport->device_desc.bDeviceProtocol);
  if (hport->iManufacturer != nullptr || hport->iProduct != nullptr) {
    ESP_LOGI(TAG, "  %s %s", hport->iManufacturer != nullptr ? hport->iManufacturer : "",
             hport->iProduct != nullptr ? hport->iProduct : "");
  }

  uint8_t interfaces = hport->config.config_desc.bNumInterfaces;
  if (interfaces > CONFIG_USBHOST_MAX_INTERFACES) {
    // The descriptor is the device's word for how many it has; the array is
    // ours. Believing the device over our own array is how a stack walks off
    // the end of one.
    ESP_LOGW(TAG, "  it claims %u interfaces and only %d were stored", interfaces,
             CONFIG_USBHOST_MAX_INTERFACES);
    interfaces = CONFIG_USBHOST_MAX_INTERFACES;
  }

  int hci_interface = -1;
  bool vendor_class = false;
  for (uint8_t i = 0; i < interfaces; i++) {
    const struct usb_interface_descriptor *desc = &hport->config.intf[i].altsetting[0].intf_desc;
    ESP_LOGI(TAG, "  interface %u: class %02x subclass %02x protocol %02x", i,
             desc->bInterfaceClass, desc->bInterfaceSubClass, desc->bInterfaceProtocol);
    if (hci_interface >= 0 || desc->bInterfaceSubClass != 0x01 ||
        desc->bInterfaceProtocol != 0x01) {
      continue;
    }
    // E0/01/01 is the Bluetooth primary controller as the USB class defines
    // it. FF/01/01 is the same interface wearing a vendor coat, which whole
    // families of dongles do so that Windows loads the manufacturer's stack
    // instead of the generic one -- the Broadcom this was measured against is
    // one of them, reporting ff/01/01 on interfaces 0 and 1 and even ff at the
    // device level. Linux does not treat that as a different kind of device
    // either: btusb.c binds it with
    //
    //     USB_VENDOR_AND_INTERFACE_INFO(0x0a5c, 0xff, 0x01, 0x01)
    //
    // and carries a dozen more vendors on the same line. So the subclass and
    // the protocol are what say Bluetooth here; the class only says who wrote
    // the driver they were hoping for.
    if (desc->bInterfaceClass == 0xE0 || desc->bInterfaceClass == 0xFF) {
      hci_interface = (int) i;
      vendor_class = desc->bInterfaceClass == 0xFF;
    }
  }

  // Those `[E/usbh_core] Do not support Class:...` lines just above are
  // CherryUSB's, and they are expected rather than a fault. It prints one per
  // interface for which no class driver is registered -- and none is, on
  // purpose: its own Bluetooth driver is switched off for ESP-IDF, and this
  // component drives the device itself from the enumeration event instead.
  // Read its source rather than its log level: after that message it fires
  // USBH_EVENT_INTERFACE_UNSUPPORTED and `continue`s, leaving `ret` untouched,
  // so enumeration still succeeded and the device stays exactly where it is.
  // Four red lines that mean nothing are worth one line that says so.
#ifndef HCI_USB_IDF
  ESP_LOGI(TAG, "  the \"Do not support Class\" lines above are CherryUSB's and are expected:");
  ESP_LOGI(TAG, "  no class driver is registered for this, and none is wanted -- it is driven here");
#endif

  if (hci_interface < 0) {
    /* Said, rather than the silence this used to end in: a hub or a USB stick
       in the socket listed its interfaces above and then nothing happened at
       all, which reads exactly like a dongle that does not work. */
    bool hub = hport->device_desc.bDeviceClass == 0x09;
    for (uint8_t i = 0; i < interfaces; i++)
      hub = hub || hport->config.intf[i].altsetting[0].intf_desc.bInterfaceClass == 0x09;
    if (hub) {
#ifdef HCI_USB_IDF
      ESP_LOGW(TAG, "  this is a USB hub, and a dongle cannot be reached through it here: ESP-IDF's "
                    "USB host has no transaction translator on an ESP32-P4 (so no full-speed device "
                    "behind a hub on the high-speed controller -- its own documentation says so) and "
                    "this build carries no hub support. Plug the dongle into the socket itself.");
#else
      ESP_LOGW(TAG, "  this is a USB hub. A dongle plugged into it is looked for when it arrives, but "
                    "a dongle has only ever been proved plugged into the socket itself -- try that "
                    "first.");
#endif
    } else {
      ESP_LOGW(TAG, "  no interface here is a Bluetooth controller (subclass 01, protocol 01), so this "
                    "is not a dongle; it is left alone");
    }
    return;
  }
  if (vendor_class) {
    ESP_LOGI(TAG,
             "  interface %d is vendor class but 01/01, which is how Broadcom and friends "
             "ship an HCI interface; asking it who it is",
             hci_interface);
  } else {
    ESP_LOGI(TAG, "  interface %d is a Bluetooth controller; asking it who it is", hci_interface);
  }

  // One at a time. A second dongle would need a second set of buffers, and
  // there is one socket on the boards this runs on.
  if (this->probing_) {
    ESP_LOGW(TAG, "  already talking to one, leaving this one alone");
    return;
  }
  this->probing_ = true;

  auto *request = new ProbeRequest{this, hub_index, hub_port, (uint8_t) hci_interface};  // NOLINT
  if (xTaskCreate(hci_probe_task, "portall_bt", 4096, request, 5, nullptr) != pdPASS) {
    ESP_LOGE(TAG, "  could not start the task that would have asked");
    delete request;
    this->probing_ = false;
  }
}

// The major device class, out of the 24-bit Class of Device. Worth decoding
// rather than printing the number, because it is what tells a headset from a
// telephone at a glance -- and a headset is the reason this whole route
// exists.
static const char *device_kind(uint32_t cod) {
  switch ((cod >> 8) & 0x1F) {
    case 0x01:
      return "computer";
    case 0x02:
      return "phone";
    case 0x03:
      return "network";
    case 0x04:
      return "audio/video";
    case 0x05:
      return "peripheral";
    case 0x06:
      return "imaging";
    case 0x07:
      return "wearable";
    case 0x08:
      return "toy";
    case 0x09:
      return "health";
    default:
      return "unclassified";
  }
}

// What an inquiry has already reported, so a device seen six times is one
// line. Addresses rather than a count: a controller repeats a device for as
// long as it keeps hearing it, and a log that repeats with it cannot be read.
struct Seen {
  uint8_t address[8][6];
  uint8_t count;

  bool add(const uint8_t *addr) {
    for (uint8_t i = 0; i < this->count; i++) {
      if (memcmp(this->address[i], addr, 6) == 0) {
        return false;
      }
    }
    if (this->count < 8) {
      memcpy(this->address[this->count], addr, 6);
      this->count++;
    }
    return true;
  }
};

// One entry of an inquiry result. The three event shapes carry the same
// fourteen bytes in two different arrangements, and the difference is a single
// reserved byte:
//
//   Inquiry Result (0x02)        addr[0..5] psrm[6] resv[7..8] cod[9..11]  clk[12..13]
//   ...with RSSI   (0x22)        addr[0..5] psrm[6] resv[7]    cod[8..10]  clk[11..12] rssi[13]
//   Extended       (0x2F)        as 0x22, then 240 bytes of advertising data
//
// So both are fourteen bytes long and the Class of Device is NOT in the same
// place. Reading it at one offset for both would put the reserved byte in the
// middle of it and call a headset a toy.
static constexpr uint8_t INQUIRY_ENTRY = 14;

// The friendly name, out of an extended inquiry response. EIR is a run of
// (length, type, value) pieces, and 0x09 is the complete local name with 0x08
// the shortened one -- so a speaker says "JBL Flip 5" here and an address
// stops being the only thing a person can go on.
static bool eir_name(const uint8_t *eir, uint32_t len, char *out, uint32_t room) {
  uint32_t at = 0;
  while (at + 1 < len) {
    const uint32_t piece = eir[at];
    if (piece == 0) {
      break;  // the padding that ends every EIR
    }
    if (at + 1 + piece > len) {
      break;  // a length the bytes do not back up
    }
    const uint8_t type = eir[at + 1];
    if (type == 0x09 || type == 0x08) {
      uint32_t take = piece - 1;
      if (take > room - 1) {
        take = room - 1;
      }
      memcpy(out, &eir[at + 2], take);
      out[take] = 0;
      return take > 0;
    }
    at += 1 + piece;
  }
  return false;
}

static void report_found(const uint8_t *entry, bool has_rssi, const char *name, Seen *seen) {
  if (!seen->add(entry)) {
    return;
  }
  const uint8_t at = has_rssi ? 8 : 9;
  const uint32_t cod =
      (uint32_t) entry[at] | ((uint32_t) entry[at + 1] << 8) | ((uint32_t) entry[at + 2] << 16);
  // A device that publishes no extended inquiry response has no name to give,
  // and in inquiry mode 2 the controller reports it with the plain
  // with-RSSI event rather than the extended one. That is the specification
  // working, not a lookup that failed, so the line simply ends.
  char tail[40] = "";
  if (name != nullptr) {
    snprintf(tail, sizeof(tail), "  \"%s\"", name);
  }
  if (has_rssi) {
    ESP_LOGI(TAG, "  found %02X:%02X:%02X:%02X:%02X:%02X  %-12s %4d dBm%s", entry[5], entry[4],
             entry[3], entry[2], entry[1], entry[0], device_kind(cod), (int) (int8_t) entry[13],
             tail);
  } else {
    ESP_LOGI(TAG, "  found %02X:%02X:%02X:%02X:%02X:%02X  %-12s%s", entry[5], entry[4], entry[3],
             entry[2], entry[1], entry[0], device_kind(cod), tail);
  }
}

void PortallBT::inquire_(struct usbh_hubport *hport, uint8_t intf,
                         struct usb_endpoint_descriptor *events) {
  if (this->inquiry_seconds_ == 0) {
    return;
  }

  // The general inquiry access code, 0x9E8B33, little-endian on the wire. Then
  // the duration in units of 1.28 seconds, and 0 for "report everything you
  // hear" rather than a number of devices.
  uint8_t length = (uint8_t) ((this->inquiry_seconds_ * 100 + 127) / 128);
  if (length < 1) {
    length = 1;
  }
  if (length > 0x30) {
    length = 0x30;  // the specification's own ceiling, 61 seconds
  }
  const uint8_t params[5] = {0x33, 0x8B, 0x9E, length, 0x00};

  // Ask for results that carry an RSSI and an extended inquiry response before
  // inquiring, because the default -- mode 0 -- gives an address and a class
  // and nothing else, which is what the first run of this printed. Mode 2 is
  // where a speaker's own name comes from. A controller that will not do 2 is
  // offered 1, and one that will not do either keeps the plain results: this
  // is a better log, never a requirement.
  static const char *const modes[] = {"extended results", "results with RSSI"};
  for (uint8_t mode = 2; mode >= 1; mode--) {
    const uint8_t wanted[1] = {mode};
    if (hci_command(hport, intf, HCI_WRITE_INQUIRY_MODE, wanted, 1) < 0) {
      break;
    }
    Waited asked{};
    const int len = hci_await(hport, events, HCI_WRITE_INQUIRY_MODE, 1500, &asked);
    if (len >= 6 && g_hci_evt[5] == 0x00) {
      ESP_LOGI(TAG, "  asking for %s", modes[2 - mode]);
      break;
    }
  }

  ESP_LOGI(TAG, "listening for Bluetooth devices for about %u seconds",
           (unsigned) ((length * 128) / 100));

  const int sent = hci_command(hport, intf, HCI_INQUIRY, params, sizeof(params));
  if (sent < 0) {
    ESP_LOGW(TAG, "  the inquiry would not go out (%d)", sent);
    return;
  }

  // An inquiry answers with Command STATUS, not Command Complete: it is a
  // command that takes time, so the controller says "started" and the result
  // arrives later as its own events. Asking hci_ask for it would wait for a
  // Command Complete that is never coming.
  Seen seen{};
  Waited saw{};
  const uint32_t deadline = (uint32_t) (length * 1280) + 4000;
  const uint32_t started = now_ms();
  bool accepted = false;
  uint8_t found = 0;

  while (now_ms() - started < deadline) {
    const int len = hci_next_event(hport, events, deadline - (now_ms() - started), &saw);
    if (len < 3) {
      // Three is an event: a code, a parameter length, and one byte of
      // parameters. SIX was the threshold here for one run and it is the
      // minimum of a Command COMPLETE, borrowed from the function that waits
      // for one -- and Inquiry Complete is three bytes long, so the end of
      // every inquiry was being thrown away at the door. The panel's log said
      // "the inquiry never finished" fourteen seconds after a scan that had
      // finished on time. Each case below checks its own length now.
      if (len < 0) {
        break;
      }
      continue;
    }

    switch (g_hci_evt[0]) {
      case HCI_EVENT_COMMAND_STATUS: {
        if (len < 6) {
          break;  // status, credit and the opcode it is about
        }
        const uint16_t about = (uint16_t) (g_hci_evt[4] | (g_hci_evt[5] << 8));
        if (about == HCI_INQUIRY) {
          if (g_hci_evt[2] != 0x00) {
            ESP_LOGW(TAG, "  the controller refused the inquiry, status %02x", g_hci_evt[2]);
            return;
          }
          accepted = true;
        }
        break;
      }
      case HCI_EVENT_INQUIRY_RESULT:
      case HCI_EVENT_INQUIRY_RESULT_RSSI: {
        const bool rssi = g_hci_evt[0] == HCI_EVENT_INQUIRY_RESULT_RSSI;
        const uint8_t entries = g_hci_evt[2];
        for (uint8_t i = 0; i < entries; i++) {
          const uint32_t at = 3u + (uint32_t) i * INQUIRY_ENTRY;
          if (at + INQUIRY_ENTRY > (uint32_t) len) {
            break;  // the device's own count, believed no further than the bytes
          }
          const uint8_t before = seen.count;
          report_found(&g_hci_evt[at], rssi, nullptr, &seen);
          if (seen.count != before) {
            found++;
          }
        }
        break;
      }
      case HCI_EVENT_EXTENDED_INQUIRY_RESULT: {
        if (len >= 3 + INQUIRY_ENTRY) {
          char name[32];
          const bool named = eir_name(&g_hci_evt[3 + INQUIRY_ENTRY],
                                      (uint32_t) len - (3 + INQUIRY_ENTRY), name, sizeof(name));
          const uint8_t before = seen.count;
          report_found(&g_hci_evt[3], true, named ? name : nullptr, &seen);
          if (seen.count != before) {
            found++;
          }
        }
        break;
      }
      case HCI_EVENT_INQUIRY_COMPLETE:
        ESP_LOGI(TAG, "inquiry finished, status %02x, %u device%s heard", g_hci_evt[2],
                 (unsigned) found, found == 1 ? "" : "s");
        return;
      default:
        break;
    }
  }

  if (!accepted) {
    ESP_LOGW(TAG, "  the controller never acknowledged the inquiry");
  } else {
    ESP_LOGW(TAG, "  the inquiry never finished; %u device%s heard", (unsigned) found,
             found == 1 ? "" : "s");
  }
}

// ---------------------------------------------------------------------------
// The HCI transport: what makes a USB dongle Bluedroid's controller.
// ---------------------------------------------------------------------------
//
// This is NOT VHCI, which is what it was nearly written against.
// `esp_vhci_host_send_packet()` belongs to the ESP32's own controller, and
// components/bt/controller/CMakeLists.txt exposes that header only when the
// controller is enabled -- so on a P4 there is no esp_bt.h to call at all.
// Bluedroid's own hci_hal_h4.c guards its include with
// `#if (BT_CONTROLLER_INCLUDED == TRUE)` and goes through esp_bluedroid_hci.h
// instead, which is Espressif's supported hook for exactly this case: a host
// with somebody else's controller.
//
// What crosses those three function pointers is H4 -- one leading byte saying
// what the rest is. The useful part is that USB has already made the same
// split physically, so this is a demultiplex rather than a translation, and it
// is why Linux's btusb.c has the same shape:
//
//     0x01 command  -> the control endpoint, as a class request
//     0x02 ACL      -> the bulk pair
//     0x03 SCO      -> isochronous, which is not carried here
//     0x04 event    <- the interrupt IN endpoint
#ifdef CONFIG_BT_BLUEDROID_ENABLED

static constexpr uint8_t H4_COMMAND = 0x01;
static constexpr uint8_t H4_ACL = 0x02;
static constexpr uint8_t H4_SCO = 0x03;
static constexpr uint8_t H4_EVENT = 0x04;

// Where the dongle is, filled in by the probe once it has one that answers.
// File scope for the same reason g_instance is: these are plain C function
// pointers with no user argument, and there is one bus and one dongle.
struct HciLink {
  struct usbh_hubport *hport;
  struct usb_endpoint_descriptor *events;
  struct usb_endpoint_descriptor *acl_in;
  struct usb_endpoint_descriptor *acl_out;
  uint8_t intf;
  volatile bool up;
  // Which dongle this is, counted from one. A send or a reader that started on
  // the dongle before cannot end the one after it by failing late.
  volatile uint32_t generation;
};
static HciLink g_link{};
static const esp_bluedroid_hci_driver_callbacks_t *g_host_cb = nullptr;

// ---------------------------------------------------------------------------
// A controller that goes away, and comes back
// ---------------------------------------------------------------------------
//
// hci_ledger.h says what Bluedroid does when a controller vanishes, which is
// to wait for ever. From the moment the stack is up, this transport keeps the
// ledger, answers for a controller that is gone, and hands the same dongle back
// to Bluedroid when it returns -- told everything it had been told, so nothing
// above this line has to know it was ever away.
static HciLedger g_ledger;
static SemaphoreHandle_t g_ledger_lock = nullptr;
// Bluedroid is up and its controller is gone: everything it sends is answered
// here and nothing reaches a dongle. Only once the stack is UP: during its own
// startup Bluedroid parses every answer and asserts on one it cannot read, and
// a panel that reboots is worse than a Bluetooth that waits.
static volatile bool g_stack_up = false;
static volatile bool g_away = false;
static uint32_t g_answered_away = 0;
static uint32_t g_acl_dropped_away = 0;
// The readers still running. A dongle that comes back gets new ones, and they
// must not share the frame buffers with the old ones for even one packet.
static std::atomic<int> g_readers{0};

// Answers for a controller that is not there, waiting for the LOOP to hand
// them to Bluedroid -- never from inside hci_drv_send, which runs on
// Bluedroid's own HCI task half way through sending the command being
// answered. Room for the worst lost(): eight refused commands, four ended
// operations and sixteen links.
static uint8_t g_outbox[4096];
static size_t g_outbox_used = 0;
static uint32_t g_outbox_dropped = 0;

// How long a controller that is still THERE may leave a command unanswered
// before it is answered for. Bluedroid's own limit is eight seconds and all it
// does then is log -- its one credit stays spent and Bluetooth stops for good,
// which from a panel is a remote that does nothing until a restart.
static constexpr uint32_t ANSWER_LIMIT_MS = 5000;

// One command answered for is a dongle that dropped an answer. Two within a
// minute is a dongle that has stopped, and with `transport: idf` it is
// restarted from this side of the cable -- at most once every ten minutes, so
// one that never recovers is not cycled for ever.
static constexpr uint8_t RESTART_STRIKES = 2;
static constexpr uint32_t STRIKE_WINDOW_MS = 60000;
static constexpr uint32_t RESTART_SPACING_MS = 600000;

static void ledger_lock() {
  if (g_ledger_lock != nullptr)
    xSemaphoreTake(g_ledger_lock, portMAX_DELAY);
}
static void ledger_unlock() {
  if (g_ledger_lock != nullptr)
    xSemaphoreGive(g_ledger_lock);
}

#ifdef USE_PORTALL_CARPLAY_WIRE
static carplay_wire::SdpTrace g_carplay_sdp;
static void trace_carplay_sdp(bool tx, const uint8_t *p, size_t n) {
  ledger_lock();
  const auto v = g_carplay_sdp.observe(tx,p,n);
  ledger_unlock();
  if (v.kind == 1) ESP_LOGI(TAG,"SDP %s L2CAP request cid=%04x",tx?"TX":"RX",v.cid);
  else if (v.kind == 2) ESP_LOGI(TAG,"SDP %s L2CAP response cid=%04x result=%u",tx?"TX":"RX",v.cid,v.value);
  else if (v.kind == 3) ESP_LOGI(TAG,"SDP %s pdu=%02x cid=%04x uuid_mask=%02x value=%u",tx?"TX":"RX",v.pdu,v.cid,v.uuid_mask,v.value);
}
#endif

// With the ledger locked.
static void outbox_put(const uint8_t *event, uint16_t len, void *arg) {
  (void) arg;
  if (g_outbox_used + 2u + len > sizeof(g_outbox)) {
    g_outbox_dropped++;
    return;
  }
  g_outbox[g_outbox_used] = (uint8_t) (len & 0xFF);
  g_outbox[g_outbox_used + 1] = (uint8_t) (len >> 8);
  memcpy(&g_outbox[g_outbox_used + 2], event, len);
  g_outbox_used += 2u + len;
}

// From the loop. Bluedroid copies what it is handed (host_recv_pkt_cb in
// hci_hal_h4.c, v5.5.5) and queues it for its own task, so one frame on the
// stack is enough.
static unsigned deliver_outbox() {
  unsigned delivered = 0;
  uint8_t frame[1 + 2 + 255];
  while (true) {
    ledger_lock();
    if (g_outbox_used == 0) {
      ledger_unlock();
      break;
    }
    uint16_t len = (uint16_t) (g_outbox[0] | (g_outbox[1] << 8));
    const size_t entry = 2u + len;
    if (len > sizeof(frame) - 1)
      len = (uint16_t) (sizeof(frame) - 1);
    frame[0] = 0x04;  // H4: an event
    memcpy(&frame[1], &g_outbox[2], len);
    memmove(g_outbox, &g_outbox[entry], g_outbox_used - entry);
    g_outbox_used -= entry;
    ledger_unlock();
    if (g_host_cb != nullptr && g_host_cb->notify_host_recv != nullptr)
      g_host_cb->notify_host_recv(frame, (uint16_t) (len + 1));
    delivered++;
  }
  return delivered;
}

// The dongle that `generation` names is gone. Every path that can notice --
// either reader, or a send -- comes here, and only the first one for that
// dongle says so; the ledger is asked every time, because a command can join
// the waiting list between two of them.
static void controller_lost(uint32_t generation, const char *noticed) {
  ledger_lock();
  if (generation != g_link.generation) {
    ledger_unlock();
    return;  // a dongle that has already been replaced
  }
  const bool first = g_link.up;
  g_link.up = false;
  unsigned answered = 0;
  if (g_stack_up) {
    g_away = true;
    answered = g_ledger.lost(outbox_put, nullptr);
  }
  ledger_unlock();
  if (!first)
    return;
  if (g_stack_up) {
    ESP_LOGW(TAG, "the dongle is gone (%s). Bluetooth carries on without it: %u answer(s) given in "
                  "its place, every link closed -- plug the same dongle back in and it is taken back "
                  "without a restart",
             noticed, answered);
  } else {
    ESP_LOGW(TAG, "the dongle stopped answering (%s) before Bluedroid had finished starting on it; "
                  "only a restart of the panel gives it a controller again",
             noticed);
  }
}

// DMA touches these, so they go where CherryUSB puts its own, exactly like the
// probe's. Separate from the probe's buffers because they are live at the same
// time as each other: Bluedroid sends from its task while two tasks of ours
// read.
static USB_NOCACHE_RAM_SECTION USB_MEM_ALIGNX uint8_t g_tx_cmd[264];
static USB_NOCACHE_RAM_SECTION USB_MEM_ALIGNX uint8_t g_tx_acl[1100];
static USB_NOCACHE_RAM_SECTION USB_MEM_ALIGNX uint8_t g_rx_acl_pkt[512];

// These two are NOT written by DMA -- every packet lands in a staging buffer
// and is memcpy'd here -- so they are ordinary memory and may start at any
// offset. That distinction is the whole of the alignment fault this file
// already records: it is the buffer handed to the controller that must be on a
// 64-byte line, not the one assembled by hand.
static uint8_t g_rx_evt_frame[264];
static uint8_t g_rx_acl_frame[1100];

// One urb per endpoint, kept for the life of the link, because CherryUSB
// stores the DATA0/DATA1 toggle IN THE URB. The event reader deliberately
// reuses g_event_urb, the one the probe just finished with: a fresh urb would
// restart at DATA0 against a device that has been alternating since the reset,
// and every second packet would be discarded -- the "one, miss, one, miss"
// fault recorded above, which cost a round trip to a board to find once.
static struct usbh_urb g_acl_in_urb;
static struct usbh_urb g_acl_out_urb;

// Errors are counted rather than printed, and only the first of each kind
// reaches the log. A transport fault repeats at the rate of the traffic, and a
// log that scrolls is a log nobody reads -- the same rule the sender's error
// caps live under.
static uint32_t g_tx_errors = 0;
static uint32_t g_sco_dropped = 0;

// The first few frames handed up, said out loud. Bluedroid's startup is a
// dozen commands and it refuses the first malformed answer with an assert
// that names its own parser and nothing about what it was given -- so a fault
// in this transport arrives as a board that reboots and a line about
// somebody else's file. Reporting the boring frames is what this project has
// twice had to learn: the evidence is in what went right up to the failure.
// SIXTY-FOUR of them, and the number is the lesson: it was twelve, and
// Bluedroid's startup asserted on the THIRTEENTH frame. Twelve well-formed
// answers were printed, the crash was on the next one, and the log stopped
// exactly one line before the evidence it exists to carry.
//
// A budget on a diagnostic is a guess about where the fault is, and this one
// guessed wrong by a single line. Bluedroid sends about thirty commands while
// it starts -- reset, the buffer sizes, flow control, the local features, the
// BLE reads -- so the cap is above the whole sequence now. A panel that gets
// past startup pays thirty lines once and nothing afterwards.
static constexpr uint8_t FRAMES_REPORTED = 64;
static uint8_t g_frames_said = 0;

// And the line has to REACH THE WIRE before the frame reaches Bluedroid,
// which is the second way this diagnostic lost the evidence it exists for.
//
// ESPHome buffers a log written from any task but its own loop -- the boot
// dump says so, `Task Log Buffer Size: 768 bytes` -- and the LOOP drains it.
// These lines are written from the reader task, so they sit in that ring
// until the main loop next runs; when Bluedroid asserts and the firmware
// aborts, whatever is still in it is lost. The sixteenth frame, the one the
// assert is about, arrived as `[I][portall_b` and stopped.
//
// So while the reporter is still talking, the reader pauses after each line.
// It costs a second and a half spread over the whole of Bluedroid's startup,
// once, on a firmware that is a probe -- against the alternative of never
// being able to name the frame that crashes. Each command has an eight-second
// timeout, so twenty milliseconds is nothing to the host.
static constexpr uint32_t REPORT_SETTLE_MS = 20;

static void say_frame(const char *what, const uint8_t *frame, uint32_t len, bool is_acl = false) {
  if (g_frames_said >= FRAMES_REPORTED) {
    return;
  }
  g_frames_said++;

  // A Command Complete says which command it answers, and that is the one
  // thing worth reading: it turns "the thirteenth frame" into an opcode that
  // can be looked up in the specification. Its shape is code, parameter
  // length, num_hci_command_packets, then the opcode little-endian.
  //
  // Printed as words rather than as four hex bytes, because the first version
  // made a reader decode `0e 05 01 0f` by hand to find 0x200F -- and the byte
  // that names the command is split across two of them.
  if (frame[0] == 0x0E && len >= 5) {
    const uint16_t opcode = (uint16_t) (frame[3] | (frame[4] << 8));
    ESP_LOGI(TAG, "  %u: %s %u bytes, complete for opcode %04x, %u parameters",
             (unsigned) g_frames_said, what, (unsigned) len, opcode, frame[1]);
    vTaskDelay(pdMS_TO_TICKS(REPORT_SETTLE_MS));
    return;
  }
  // An ACL packet is not an event and its first two bytes are not a code and a
  // parameter count: they are a 12-bit connection handle with two 2-bit flags
  // above it, little-endian, and the LENGTH is the two bytes after. Printed
  // the event way, a panel's first real connection read
  //
  //     ACL 20 bytes, code 0c, 32 parameters
  //
  // where `0c` is half a handle and `32` is the other half with the
  // packet-boundary flag folded in -- three numbers, none of them true. It was
  // never noticed because nothing had carried ACL until a speaker connected.
  if (is_acl && len >= 4) {
    const uint16_t header = (uint16_t) (frame[0] | (frame[1] << 8));
    ESP_LOGI(TAG, "  %u: ACL %u bytes, handle %03x, %u of payload", (unsigned) g_frames_said,
             (unsigned) len, header & 0x0FFF, (unsigned) (frame[2] | (frame[3] << 8)));
    vTaskDelay(pdMS_TO_TICKS(REPORT_SETTLE_MS));
    return;
  }
  ESP_LOGI(TAG, "  %u: %s %u bytes, code %02x, %u parameters", (unsigned) g_frames_said, what,
           (unsigned) len, frame[0], len > 1 ? frame[1] : 0);
  vTaskDelay(pdMS_TO_TICKS(REPORT_SETTLE_MS));
}

// A declared length this reader cannot hold. It cannot happen -- an event is
// at most 257 bytes and ACL is bounded by the buffer size this host tells the
// controller -- but a reader that silently keeps reading past its own array is
// how one becomes the other, so it says so and starts again rather than
// carrying on with a frame it cannot finish.
static bool too_long(const char *what, uint32_t want, uint32_t room) {
  if (want <= room) {
    return false;
  }
  ESP_LOGE(TAG, "a %s frame says it is %u bytes and there is room for %u; resynchronising", what,
           (unsigned) want, (unsigned) room);
  return true;
}

static bool link_gone(int err) {
  return err == -USB_ERR_NODEV || err == -USB_ERR_NOTCONN || err == -USB_ERR_SHUTDOWN;
}

// Bluedroid calls this from its own HCI task. It blocks until the dongle has
// taken the bytes, which is what check_send_available() being unconditionally
// true means: there is never a send in flight to wait for.
static void hci_drv_send(uint8_t *data, uint16_t len) {
  if (data == nullptr || len < 2) {
    return;
  }
  const uint8_t kind = data[0];
  const uint8_t *body = data + 1;
  const uint16_t body_len = (uint16_t) (len - 1);
#ifdef USE_PORTALL_CARPLAY_WIRE
  // Copy, never edit Bluedroid-owned memory. Record the normalized command
  // in the ledger as well, so dongle recovery replays the same wire bytes.
  uint8_t eir_cmd[244];
  if (kind == H4_COMMAND && carplay_wire::is_eir_command(body,body_len)) {
    memcpy(eir_cmd,body,body_len);
    const auto fixed=carplay_wire::normalize_eir(eir_cmd,body_len);
    if(fixed) ESP_LOGI(TAG,"CarPlay EIR normalized %u UUID(s)",fixed);
    body=eir_cmd;
  }
#endif

  // One look, under the lock, at which dongle this goes to -- or whether it
  // goes to none and is answered here.
  ledger_lock();
  if (!g_link.up) {
    if (g_away && kind == H4_COMMAND) {
      g_ledger.answer_for(body, body_len, outbox_put, nullptr);
      g_answered_away++;
    } else if (g_away && kind == H4_ACL) {
      g_acl_dropped_away++;
    }
    ledger_unlock();
    return;
  }
  const uint32_t generation = g_link.generation;
  if (kind == H4_COMMAND)
    g_ledger.note_sent(body, body_len, now_ms());
  ledger_unlock();

  if (kind == H4_COMMAND) {
#ifdef USE_PORTALL_CARPLAY_WIRE
    if (body_len >= 3 && body[0] == 0x1c && body[1] == 0x04)
      ESP_LOGI(TAG, "HCI 041c sent");
    if (body_len == 12 && body[0] == 0x2b && body[1] == 0x04)
      ESP_LOGI(TAG, "HCI SSP local IO=%u OOB=%u auth=%u", body[9],body[10],body[11]);
#endif
    if (body_len > sizeof(g_tx_cmd)) {
      ESP_LOGE(TAG, "a %u-byte HCI command will not fit; dropping it", (unsigned) body_len);
      return;
    }
    // The same class request the probe uses, and deliberately not sharing its
    // hci_command(): that one builds an opcode, and Bluedroid hands over a
    // packet that is already built.
    struct usb_setup_packet *setup = g_link.hport->setup;
    setup->bmRequestType = USB_REQUEST_DIR_OUT | USB_REQUEST_CLASS | USB_REQUEST_RECIPIENT_DEVICE;
    setup->bRequest = 0x00;
    setup->wValue = 0;
    setup->wIndex = g_link.intf;
    setup->wLength = body_len;
    memcpy(g_tx_cmd, body, body_len);
    const int err = usbh_control_transfer(g_link.hport, setup, g_tx_cmd);
    if (err < 0) {
      if (g_tx_errors++ == 0) {
        ESP_LOGE(TAG, "the dongle refused an HCI command (%d); further ones are counted only", err);
      }
      if (link_gone(err)) {
        controller_lost(generation, "an HCI command found it gone");
      }
    }
    return;
  }

  if (kind == H4_ACL) {
    if (g_link.acl_out == nullptr || body_len > sizeof(g_tx_acl)) {
      return;
    }
#ifdef USE_PORTALL_CARPLAY_WIRE
    trace_carplay_sdp(true,body,body_len);
#endif
    memcpy(g_tx_acl, body, body_len);
    usbh_bulk_urb_fill(&g_acl_out_urb, g_link.hport, g_link.acl_out, g_tx_acl, body_len, 1000,
                       nullptr, nullptr);
    const int err = usbh_submit_urb(&g_acl_out_urb);
    if (err < 0) {
      if (g_tx_errors++ == 0) {
        ESP_LOGE(TAG, "the dongle refused ACL data (%d); further ones are counted only", err);
      }
      if (link_gone(err)) {
        controller_lost(generation, "ACL data found it gone");
      }
    }
    return;
  }

  if (kind == H4_SCO) {
    // SCO is the isochronous alternate settings, and nothing here selects one.
    // That means a headset's MICROPHONE and a telephone call, not music: A2DP
    // is ACL. Said once so it is a known gap rather than a mystery.
    if (g_sco_dropped++ == 0) {
      ESP_LOGW(TAG, "SCO audio is not carried over this transport (voice calls, not music)");
    }
  }
}

// Always true, and that is a statement about hci_drv_send rather than about
// the dongle: it does not return until the transfer is done, so there is never
// anything outstanding for the host to wait behind. The consequence is that
// notify_host_send_available() is never needed -- and never calling it from
// inside send() also keeps this off the reentrant path back into Bluedroid's
// own task.
// And true while the controller is AWAY: Bluedroid holds what it cannot send
// in queues that block it when they fill, so it is better answered here at
// once than left to queue against a dongle that may never come back.
static bool hci_drv_check_send_available(void) { return g_link.up || g_away; }

static esp_err_t hci_drv_register_host_callback(
    const esp_bluedroid_hci_driver_callbacks_t *callback) {
  g_host_cb = callback;
  return ESP_OK;
}

static const esp_bluedroid_hci_driver_operations_t g_hci_ops = {
    .send = hci_drv_send,
    .check_send_available = hci_drv_check_send_available,
    .register_host_callback = hci_drv_register_host_callback,
};

// Events, reassembled a packet at a time exactly the way the probe proved, and
// handed up with the H4 byte in front. A short packet ends an event.
//
// A refusal is the NORMAL state here: an interrupt IN with nothing to report
// NAKs, and the probe measured that coming back in about eleven milliseconds.
// So a refusal is not an error to report, it is silence -- which is also why
// the pause after one is short.
static void hci_event_task(void *arg) {
  const uint32_t generation = g_link.generation;
  uint32_t mps = USB_GET_MAXPACKETSIZE(g_link.events->wMaxPacketSize);
  if (mps == 0 || mps > sizeof(g_hci_pkt)) {
    ESP_LOGE(TAG, "the event endpoint says its packets are %u bytes, which will not fit",
             (unsigned) mps);
    g_link.up = false;
    g_readers--;
    vTaskDelete(nullptr);
    return;
  }
  uint32_t filled = 0;

  while (g_link.up && g_link.generation == generation) {
    usbh_int_urb_fill(&g_event_urb, g_link.hport, g_link.events, g_hci_pkt, mps, 1000, nullptr,
                      nullptr);
    const int err = usbh_submit_urb(&g_event_urb);
    if (err < 0) {
      if (link_gone(err)) {
        controller_lost(generation, "its event endpoint is gone");
        break;
      }
      // Silence, not a lost frame: what has been read is kept.
      vTaskDelay(pdMS_TO_TICKS(5));
      continue;
    }
    if (g_event_urb.actual_length <= 0) {
      continue;
    }

    uint32_t take = (uint32_t) g_event_urb.actual_length;
    if (1 + filled + take > sizeof(g_rx_evt_frame)) {
      take = (uint32_t) sizeof(g_rx_evt_frame) - 1 - filled;
    }
    memcpy(&g_rx_evt_frame[1 + filled], g_hci_pkt, take);
    filled += take;

    const uint32_t want = event_length(&g_rx_evt_frame[1], filled);
    if (want != 0 && too_long("event", want, (uint32_t) sizeof(g_rx_evt_frame) - 1)) {
      filled = 0;
      continue;
    }
    if (want == 0 || filled < want) {
      continue;  // the header has not arrived yet, or the event has not
    }

#ifdef USE_PORTALL_CARPLAY_WIRE
    // Trace only event identifiers/status, not addresses, keys or payloads.
    const uint8_t *evt = &g_rx_evt_frame[1];
    if (evt[0] == 0x0f && want >= 6 && evt[4] == 0x1c && evt[5] == 0x04)
      ESP_LOGI(TAG, "HCI 041c Command Status: %02x credits=%u", evt[2], evt[3]);
    else if (evt[0] == 0x23 && want >= 3)
      ESP_LOGI(TAG, "HCI remote extended features complete: %02x", evt[2]);
    else if (evt[0] == 0x32 && want >= 11)
      ESP_LOGI(TAG, "HCI SSP remote IO=%u OOB=%u auth=%u", evt[8],evt[9],evt[10]);
    else if (evt[0] == 0x36 && want >= 3)
      ESP_LOGI(TAG, "HCI SSP complete status=%02x",evt[2]);
    else if (evt[0] == 0x18 && want >= 25)
      ESP_LOGI(TAG, "HCI link key notification type=%u (key not logged)",evt[24]);
    else if (evt[0] == 0x06 && want >= 3)
      ESP_LOGI(TAG, "HCI authentication complete status=%02x",evt[2]);
    else if (evt[0] == 0x31 || evt[0] == 0x33 || evt[0] == 0x17)
      ESP_LOGI(TAG, "HCI SSP event %02x", evt[0]);
#endif
    say_frame("event", &g_rx_evt_frame[1], want);
    // Noted before it is handed up, so the ledger never shows Bluedroid
    // waiting on a command it has already been answered for.
    ledger_lock();
    g_ledger.note_received(&g_rx_evt_frame[1], (uint16_t) want);
#ifdef USE_PORTALL_CARPLAY_WIRE
    if (evt[0]==0x05 && want>=6 && evt[2]==0)
      g_carplay_sdp.disconnect(carplay_wire::le16(evt+3)&0xfff);
#endif
    ledger_unlock();
    g_rx_evt_frame[0] = H4_EVENT;
    if (g_host_cb != nullptr && g_host_cb->notify_host_recv != nullptr) {
      g_host_cb->notify_host_recv(g_rx_evt_frame, (uint16_t) (want + 1));
    }
    filled = 0;
  }

  g_readers--;
  vTaskDelete(nullptr);
}

// ACL, which is where everything above a connection lives -- A2DP included.
// Its own task rather than a turn in the one above, because both endpoints
// block and a reader cannot wait on two at once. btusb submits both at the
// same time for the same reason.
static void hci_acl_task(void *arg) {
  const uint32_t generation = g_link.generation;
  uint32_t mps = USB_GET_MAXPACKETSIZE(g_link.acl_in->wMaxPacketSize);
  if (mps == 0 || mps > sizeof(g_rx_acl_pkt)) {
    ESP_LOGE(TAG, "the ACL endpoint says its packets are %u bytes, which will not fit",
             (unsigned) mps);
    g_readers--;
    vTaskDelete(nullptr);
    return;
  }
  uint32_t filled = 0;

  while (g_link.up && g_link.generation == generation) {
    usbh_bulk_urb_fill(&g_acl_in_urb, g_link.hport, g_link.acl_in, g_rx_acl_pkt, mps, 1000, nullptr,
                       nullptr);
    const int err = usbh_submit_urb(&g_acl_in_urb);
    if (err < 0) {
      if (link_gone(err)) {
        controller_lost(generation, "its ACL endpoint is gone");
        break;
      }
      vTaskDelay(pdMS_TO_TICKS(5));
      continue;
    }
    if (g_acl_in_urb.actual_length <= 0) {
      continue;
    }

    uint32_t take = (uint32_t) g_acl_in_urb.actual_length;
    if (1 + filled + take > sizeof(g_rx_acl_frame)) {
      take = (uint32_t) sizeof(g_rx_acl_frame) - 1 - filled;
    }
    memcpy(&g_rx_acl_frame[1 + filled], g_rx_acl_pkt, take);
    filled += take;

    // Same rule, ACL's own header. A bulk endpoint makes this worse rather
    // than better: 64 bytes on this dongle, so every ACL payload of 60, 124,
    // 188 ... would have hung on the short packet that never came.
    const uint32_t want = acl_length(&g_rx_acl_frame[1], filled);
    if (want != 0 && too_long("ACL", want, (uint32_t) sizeof(g_rx_acl_frame) - 1)) {
      filled = 0;
      continue;
    }
    if (want == 0 || filled < want) {
      continue;
    }

#ifdef USE_PORTALL_CARPLAY_WIRE
    trace_carplay_sdp(false,&g_rx_acl_frame[1],want);
#endif
    say_frame("ACL", &g_rx_acl_frame[1], want, true);
    g_rx_acl_frame[0] = H4_ACL;
    if (g_host_cb != nullptr && g_host_cb->notify_host_recv != nullptr) {
      g_host_cb->notify_host_recv(g_rx_acl_frame, (uint16_t) (want + 1));
    }
    filled = 0;
  }

  g_readers--;
  vTaskDelete(nullptr);
}

// The two readers, for the dongle g_link names now. False when even the event
// reader could not be started, which leaves nothing to answer Bluedroid.
static bool start_readers() {
  g_readers++;
  if (xTaskCreate(hci_event_task, "portall_bt_evt", 4096, nullptr, 6, nullptr) != pdPASS) {
    g_readers--;
    ESP_LOGE(TAG, "could not start the task that reads events, so nothing would answer Bluedroid");
    return false;
  }
  if (g_link.acl_in != nullptr) {
    g_readers++;
    if (xTaskCreate(hci_acl_task, "portall_bt_acl", 4096, nullptr, 6, nullptr) != pdPASS) {
      g_readers--;
      // Events alone are enough to bring the stack up, so this costs the data
      // path and not the milestone. An accessory must never cost the picture.
      ESP_LOGW(TAG, "could not start the ACL reader; the stack will come up but carry no data");
    }
  } else {
    ESP_LOGW(TAG, "this interface has no bulk IN endpoint, so no ACL data can arrive");
  }
  return true;
}

#endif  // CONFIG_BT_BLUEDROID_ENABLED

// Hands the dongle to Bluedroid, in the one order Espressif's header allows:
// attach the transport, THEN initialise, THEN enable. The readers start before
// enable, because the first thing enable does is send an HCI Reset and wait
// for its Command Complete -- with nothing reading the endpoint that wait can
// only time out.
void PortallBT::start_host_stack_(struct usbh_hubport *hport, uint8_t intf,
                                  struct usb_endpoint_descriptor *events,
                                  struct usb_endpoint_descriptor *acl_in,
                                  struct usb_endpoint_descriptor *acl_out) {
  if (!this->host_stack_) {
    return;
  }
  if (this->stack_up_) {
    /* A DONGLE PLUGGED IN AFTER BLUEDROID WAS STARTED ON ONE BEFORE IT. This
       used to be the end of Bluetooth until a restart, whichever dongle it
       was; the same one coming back is now taken back. See rejoin_(). */
    this->rejoin_(hport, intf, events, acl_in, acl_out);
    return;
  }
#ifdef CONFIG_BT_BLUEDROID_ENABLED
  if (g_ledger_lock == nullptr)
    g_ledger_lock = xSemaphoreCreateMutex();
  g_link.hport = hport;
  g_link.intf = intf;
  g_link.events = events;
  g_link.acl_in = acl_in;
  g_link.acl_out = acl_out;
  g_link.generation++;
  g_link.up = true;
  g_acl_in_urb = usbh_urb{};
  g_acl_out_urb = usbh_urb{};
  // Everything Bluedroid tells this controller from here until it is up is
  // its bring-up, and a controller that comes back is brought up the same way.
  g_ledger.set_recording_startup(true);

  esp_err_t err = esp_bluedroid_attach_hci_driver(&g_hci_ops);
  if (err != ESP_OK) {
    ESP_LOGE(TAG, "Bluedroid would not take the HCI transport (%d)", (int) err);
    g_link.up = false;
    return;
  }

  if (!start_readers()) {
    g_link.up = false;
    return;
  }

  err = esp_bluedroid_init();
  if (err != ESP_OK) {
    ESP_LOGE(TAG, "Bluedroid would not initialise (%d)", (int) err);
    g_link.up = false;
    return;
  }
  ESP_LOGI(TAG, "Bluedroid initialised; handing it the dongle");

  err = esp_bluedroid_enable();
  if (err != ESP_OK) {
    ESP_LOGE(TAG, "Bluedroid would not enable (%d) -- the transport is attached and the", (int) err);
    ESP_LOGE(TAG, "  controller answered the probe, so read the HCI traffic above this line");
    g_link.up = false;
    return;
  }

  this->stack_up_ = true;
  g_stack_up = true;
  memcpy(this->stack_addr_, this->probed_addr_, sizeof(this->stack_addr_));
  ESP_LOGI(TAG, "Bluedroid is ENABLED on a USB dongle -- a Classic host on a chip with no radio");

  // The proof, and it costs one line: this address comes out of Bluedroid,
  // which has never seen the dongle except through the three function pointers
  // above. If it matches the address the probe read for itself -- a different
  // code path, a different buffer, a different task -- then the transport is
  // carrying real answers rather than plausible ones.
  const uint8_t *addr = esp_bt_dev_get_address();
  if (addr != nullptr) {
    ESP_LOGI(TAG, "  Bluedroid reports address %02X:%02X:%02X:%02X:%02X:%02X (it should match above)",
             addr[0], addr[1], addr[2], addr[3], addr[4], addr[5]);
  }

  // Everything above is the transport. From here on it is profiles, pairing
  // and the memory of what was paired -- and none of it can be set up before
  // enable(), because every one of those calls refuses with
  // ESP_ERR_INVALID_STATE while the stack is not enabled.
  this->start_profiles_();
  // What the profiles set from here on -- the class of device, the name,
  // whether the panel can be paged -- is kept as a setting, latest value.
  ledger_lock();
  g_ledger.set_recording_startup(false);
  ledger_unlock();
#else
  (void) hport;
  (void) intf;
  (void) events;
  (void) acl_in;
  (void) acl_out;
  ESP_LOGE(TAG, "host_stack: bluedroid was asked for and CONFIG_BT_BLUEDROID_ENABLED is not set");
#endif
}

static void format_addr(const uint8_t *addr, char *out, size_t room) {
  snprintf(out, room, "%02X:%02X:%02X:%02X:%02X:%02X", addr[0], addr[1], addr[2], addr[3], addr[4],
           addr[5]);
}

/* The same dongle, back. Pulled out and put in again, knocked loose, or one
 * that reset itself and enumerated anew: before this, any of them was the end
 * of Bluetooth until somebody restarted the panel, because Bluedroid was left
 * waiting on a controller that no longer existed (hci_ledger.h says how).
 *
 * While it was away Bluedroid was answered in its place, so all that is left
 * is to bring the controller to where the old one was and hand it over. It is
 * told everything Bluedroid told the one before -- the whole bring-up, then
 * the latest value of every setting since -- through the probe's own command
 * and event path, before any reader task exists, so no answer to a setting is
 * ever mistaken for an answer Bluedroid is waiting for. A setting Bluedroid
 * changes while that runs is caught by the ledger's change count, and the
 * telling starts again.
 *
 * A DIFFERENT dongle is refused. Bluedroid read the first one's address when
 * it started and keeps it, every pairing was made with it, and a controller
 * with another address under the same stack would fail every one of them --
 * so that still takes a restart, and the line says which two addresses
 * disagree. */
void PortallBT::rejoin_(struct usbh_hubport *hport, uint8_t intf, struct usb_endpoint_descriptor *events,
                        struct usb_endpoint_descriptor *acl_in, struct usb_endpoint_descriptor *acl_out) {
#ifdef CONFIG_BT_BLUEDROID_ENABLED
  if (!g_away) {
    ESP_LOGW(TAG, "a second dongle answered while Bluetooth is running on the first one; it is left "
                  "alone -- one dongle at a time");
    return;
  }
  char now_addr[18] = "unknown";
  char was_addr[18];
  if (this->probed_addr_ok_)
    format_addr(this->probed_addr_, now_addr, sizeof(now_addr));
  format_addr(this->stack_addr_, was_addr, sizeof(was_addr));
  if (!this->probed_addr_ok_ || memcmp(this->probed_addr_, this->stack_addr_, 6) != 0) {
    ESP_LOGE(TAG, "this dongle (%s) is not the one Bluetooth was started on (%s): Bluedroid keeps that "
                  "one's address and every pairing was made with it -- restart the panel to use this "
                  "one, or plug the first one back in",
             now_addr, was_addr);
    return;
  }

  // The old readers first. A reader that is still on its way out shares the
  // frame buffers the new ones are about to fill.
  for (int waited = 0; waited < 300 && g_readers.load() > 0; waited++)
    vTaskDelay(pdMS_TO_TICKS(10));
  if (g_readers.load() > 0) {
    ESP_LOGE(TAG, "the dongle is back but the tasks reading the one that went have not stopped; "
                  "restart the panel");
    return;
  }

  uint8_t cmd[3 + 255];
  for (uint8_t round = 1; round <= 3; round++) {
    ledger_lock();
    const uint32_t seen = g_ledger.changes();
    const size_t count = g_ledger.kept();
    ledger_unlock();

    unsigned told = 0, refused = 0, silent = 0;
    for (size_t i = 0; i < count; i++) {
      ledger_lock();
      const uint16_t n = g_ledger.kept_command(i, cmd);
      ledger_unlock();
      if (n < 3)
        break;
      const uint16_t opcode = (uint16_t) (cmd[0] | (cmd[1] << 8));
      if (hci_command(hport, intf, opcode, &cmd[3], cmd[2]) < 0) {
        silent++;
        if (!hport->connected) {
          ESP_LOGW(TAG, "the dongle went again while it was being given its settings back");
          return;
        }
        continue;
      }
      Waited saw;
      const int got = hci_await(hport, events, opcode, 1500, &saw);
      if (got < 0)
        silent++;
      else if (got >= 6 && g_hci_evt[5] != 0)
        refused++;
      else
        told++;
    }

    // Handed over in the same breath as the check, under the lock: a setting
    // given after this line goes to the new dongle, one given before it was
    // just told -- unless it changed while this ran, and then it is all said
    // again.
    ledger_lock();
    if (g_ledger.changes() != seen) {
      ledger_unlock();
      continue;
    }
    g_link.hport = hport;
    g_link.intf = intf;
    g_link.events = events;
    g_link.acl_in = acl_in;
    g_link.acl_out = acl_out;
    g_link.generation++;
    g_acl_in_urb = usbh_urb{};
    g_acl_out_urb = usbh_urb{};
    g_link.up = true;
    g_away = false;
    const uint32_t answered = g_answered_away;
    ledger_unlock();

    if (!start_readers()) {
      controller_lost(g_link.generation, "its reader could not be started");
      return;
    }
    if (g_host_cb != nullptr && g_host_cb->notify_host_send_available != nullptr)
      g_host_cb->notify_host_send_available();
    ESP_LOGI(TAG, "the dongle %s is back, and Bluetooth carries on without a restart: told it %u "
                  "setting(s) again (%u refused, %u unanswered); %u command(s) were answered in its "
                  "place while it was away",
             now_addr, told, refused, silent, (unsigned) answered);
    this->reconnect_soon_();
    return;
  }
  ESP_LOGE(TAG, "the dongle is back, but Bluedroid kept changing its settings while they were being "
                "given back; it stays unused -- unplug it and plug it in again");
#else
  (void) hport;
  (void) intf;
  (void) events;
  (void) acl_in;
  (void) acl_out;
#endif
}

/* A dongle that has stopped answering. With `transport: idf` it is restarted:
 * its USB port goes off and on (idf_usb_restart_dongle()), the dongle leaves
 * the bus -- which is answered for, like any unplugging -- and enumerates
 * anew, and rejoin_() hands it back to Bluedroid. CherryUSB has no way to do
 * that from here, so with it the line says what a person can do instead. */
void PortallBT::restart_mute_dongle_(uint32_t at) {
#if defined(CONFIG_BT_BLUEDROID_ENABLED) && defined(HCI_USB_IDF)
  if (this->restarted_ever_ && at - this->restarted_ms_ < RESTART_SPACING_MS) {
    ESP_LOGW(TAG, "the dongle has stopped answering again, and was restarted %u s ago; it is left "
                  "as it is -- unplug it and plug it back in",
             (unsigned) ((at - this->restarted_ms_) / 1000));
    return;
  }
  if (idf_usb_restart_dongle() == 0) {
    this->restarted_ever_ = true;
    this->restarted_ms_ = at;
    ESP_LOGW(TAG, "the dongle has stopped answering: restarting it -- its USB port is switched off "
                  "and on again, and Bluetooth carries on once it is back");
  }
#elif defined(CONFIG_BT_BLUEDROID_ENABLED)
  (void) at;
  if (!this->said_cannot_restart_) {
    this->said_cannot_restart_ = true;
    ESP_LOGW(TAG, "the dongle has stopped answering, and CherryUSB cannot restart it from here: "
                  "unplug it and plug it back in, or use `transport: idf`, which restarts it by itself");
  }
#else
  (void) at;
#endif
}

/* From the loop, once Bluetooth is up. Two jobs, both about a controller
 * Bluedroid cannot see past:
 *
 *  - the answers given in place of a controller that is gone are handed over
 *    here, on the loop's task, after the send each one answers;
 *  - and a controller that is still THERE but has not answered a command in
 *    ANSWER_LIMIT_MS is answered for. Bluedroid would wait for ever on it with
 *    its one credit spent -- every speaker, controller and remote silent until
 *    a restart, with nothing in the log after one line about a timeout. */
#ifdef USE_PORTALL_CARPLAY_WIRE
const char *PortallBT::describe_controller() const {
  if (!this->bt_enabled())
    return "portall-hci:disabled";
#ifdef CONFIG_BT_BLUEDROID_ENABLED
  // These are the existing transport observations. No HCI command, USB
  // request, inquiry, pairing, or profile change is issued by this sensor.
  if (!this->host_stack_)
    return "portall-hci:unsupported";
  if (g_stack_up && g_link.up && !g_away && g_readers.load() >= 2)
    return "portall-hci:ready";
  return "portall-hci:not_ready";
#else
  return "portall-hci:unsupported";
#endif
}
#endif

void PortallBT::transport_tick_() {
#ifdef CONFIG_BT_BLUEDROID_ENABLED
  if (!this->stack_up_)
    return;
  uint16_t first = 0;
  unsigned late = 0;
  ledger_lock();
  if (g_link.up)
    late = g_ledger.overdue(now_ms(), ANSWER_LIMIT_MS, outbox_put, nullptr, &first);
  const uint32_t overflowed = g_ledger.overflowed();
  const uint32_t dropped = g_outbox_dropped;
  ledger_unlock();
  if (late != 0) {
    this->unanswered_ += late;
    ESP_LOGE(TAG, "the dongle has not answered command %04x in %u s; answered for it so Bluetooth "
                  "does not stop (%u time(s) so far)",
             first, (unsigned) (ANSWER_LIMIT_MS / 1000), (unsigned) this->unanswered_);
    const uint32_t at = now_ms();
    if (this->strikes_ == 0 || at - this->first_strike_ms_ > STRIKE_WINDOW_MS) {
      this->strikes_ = 0;
      this->first_strike_ms_ = at;
    }
    this->strikes_ = (uint8_t) (this->strikes_ + late);
    if (this->strikes_ >= RESTART_STRIKES) {
      this->strikes_ = 0;
      this->restart_mute_dongle_(at);
    }
  }
  deliver_outbox();
  if (overflowed != 0 && !this->said_ledger_full_) {
    this->said_ledger_full_ = true;
    ESP_LOGW(TAG, "more controller settings than the ledger holds; a dongle that comes back would "
                  "miss %u of them", (unsigned) overflowed);
  }
  if (dropped != 0 && !this->said_outbox_full_) {
    this->said_outbox_full_ = true;
    ESP_LOGE(TAG, "%u answer(s) for an absent dongle did not fit and were not given", (unsigned) dropped);
  }
#endif
}

void PortallBT::probe_hci(uint8_t hub_index, uint8_t hub_port, uint8_t intf_index) {
  struct usbh_hubport *hport = usbh_find_hubport(0, hub_index, hub_port);
  if (hport == nullptr || !hport->connected) {
    this->probing_ = false;
    return;
  }

  // The FIRST interface that answered the description is the one, and it is
  // passed in rather than assumed: the SCO interface carries the same subclass
  // and protocol, so taking the last match instead of the first would leave
  // this talking HCI to the voice channel.
  struct usbh_interface_altsetting *alt = &hport->config.intf[intf_index].altsetting[0];
  const uint8_t intf = alt->intf_desc.bInterfaceNumber;
  this->probed_addr_ok_ = false;

  // Events arrive on the interrupt IN endpoint. Finding it by its attributes
  // rather than by its number, because a number is a convention and these
  // descriptors are the device's own word.
  // ACL is on the bulk pair of the same interface, and it is found here rather
  // than later for the same reason: a descriptor read once, in one place, by
  // its attributes. Only the events matter to the probe; the bulk pair matters
  // to whatever carries data afterwards, which is Bluedroid.
  struct usb_endpoint_descriptor *events = nullptr;
  struct usb_endpoint_descriptor *acl_in = nullptr;
  struct usb_endpoint_descriptor *acl_out = nullptr;
  uint8_t endpoints = alt->intf_desc.bNumEndpoints;
  if (endpoints > CONFIG_USBHOST_MAX_ENDPOINTS) {
    endpoints = CONFIG_USBHOST_MAX_ENDPOINTS;
  }
  for (uint8_t i = 0; i < endpoints; i++) {
    struct usb_endpoint_descriptor *ep = &alt->ep[i].ep_desc;
    const bool inbound = (ep->bEndpointAddress & 0x80) != 0;
    const uint8_t kind = USB_GET_ENDPOINT_TYPE(ep->bmAttributes);
    if (inbound && kind == 3 && events == nullptr) {
      events = ep;
    } else if (inbound && kind == 2 && acl_in == nullptr) {
      acl_in = ep;
    } else if (!inbound && kind == 2 && acl_out == nullptr) {
      acl_out = ep;
    }
  }
  if (events == nullptr) {
    ESP_LOGE(TAG, "interface %u has no interrupt endpoint, so events have nowhere to arrive", intf);
    this->probing_ = false;
    return;
  }
  ESP_LOGI(TAG, "  events on endpoint %02x, packet %u, interval %u", events->bEndpointAddress,
           (unsigned) USB_GET_MAXPACKETSIZE(events->wMaxPacketSize), events->bInterval);
  if (acl_in != nullptr && acl_out != nullptr) {
    ESP_LOGI(TAG, "  ACL on endpoints %02x in / %02x out, packets %u / %u",
             acl_in->bEndpointAddress, acl_out->bEndpointAddress,
             (unsigned) USB_GET_MAXPACKETSIZE(acl_in->wMaxPacketSize),
             (unsigned) USB_GET_MAXPACKETSIZE(acl_out->wMaxPacketSize));
  }

  // A device that has just been enumerated starts its endpoint at DATA0, so
  // the urb that carries the toggle starts there too. Everything after this
  // reuses it and lets the toggle alternate on its own.
  g_event_urb = usbh_urb{};

  // CherryUSB's own driver selects alternate setting 0 before it starts, so
  // this does too. A device that has alternate settings at all is entitled to
  // be told which one is wanted, and a vendor-class one that refuses costs a
  // log line rather than the probe.
  const int selected = usbh_set_interface(hport, intf, 0);
  ESP_LOGI(TAG, "  selecting altsetting 0 on interface %u returned %d", intf, selected);

  // A dongle that has just been given power and enumerated is entitled to a
  // moment before it is asked anything. Measured rather than assumed to be
  // needed: on two runs of the same firmware, the same dongle answered the
  // first Reset once and NAKed 273 reads the next time, which is what an
  // intermittent readiness looks like from here.
  vTaskDelay(pdMS_TO_TICKS(RESET_SETTLE_MS));

  // And the reset is RETRIED, for the same reason. One attempt turns a
  // controller that was not ready yet into a dongle that does not work, and
  // the two are not the same thing at all. Each attempt says so, so an
  // intermittent fault stays visible instead of being papered over.
  int len = -1;
  for (uint8_t attempt = 1; attempt <= RESET_ATTEMPTS; attempt++) {
    len = hci_ask(hport, intf, events, HCI_RESET, "HCI Reset", 1500);
    if (len >= 0) {
      if (attempt > 1) {
        ESP_LOGI(TAG, "  it answered on attempt %u of %u", attempt, RESET_ATTEMPTS);
      }
      break;
    }
    if (!hport->connected) {
      ESP_LOGW(TAG, "  the dongle was unplugged; giving up on this one");
      this->probing_ = false;
      return;
    }
    if (attempt < RESET_ATTEMPTS) {
      vTaskDelay(pdMS_TO_TICKS(RESET_RETRY_MS));
    }
  }
  if (len < 0) {
    ESP_LOGE(TAG, "the dongle did not answer HCI Reset in %u attempts", RESET_ATTEMPTS);
    this->probing_ = false;
    return;
  }
  // num_HCI_Command_Packets is how many commands the controller will accept
  // before it says otherwise. Printed because a zero there is the one reason a
  // controller that just answered would ignore everything after, and it would
  // be invisible from anywhere else.
  ESP_LOGI(TAG, "HCI Reset answered, status 00, credit %u -- the dongle is talking", g_hci_evt[2]);

  // Linux waits here too, in btbcm_reset(): "100 msec delay for module to
  // complete reset process". Taken from their code rather than invented.
  vTaskDelay(pdMS_TO_TICKS(150));

  // Everything below is decoration compared with that line, and it is what
  // turns "it answered" into something a person can check against the same
  // dongle on a PC.
  len = hci_ask(hport, intf, events, HCI_READ_LOCAL_VERSION, "Read Local Version", 1500);
  if (len >= 14) {
    /* The whole answer, not the third of it this used to print. Two of the
     * fields it threw away -- hci_rev and lmp_subver -- are precisely what
     * identifies a Realtek part and whether it is patched, so the line that
     * was supposed to say what the dongle is could not have said it. */
    const uint8_t hci_ver = g_hci_evt[6];
    const uint16_t hci_rev = (uint16_t) (g_hci_evt[7] | (g_hci_evt[8] << 8));
    const uint8_t lmp_ver = g_hci_evt[9];
    const uint16_t manufacturer = (uint16_t) (g_hci_evt[10] | (g_hci_evt[11] << 8));
    const uint16_t lmp_subver = (uint16_t) (g_hci_evt[12] | (g_hci_evt[13] << 8));

    const char *release = bluetooth_release(lmp_ver);
    const char *maker = maker_name(manufacturer);
    // The raw numbers stay on the line. They are what anybody comparing this
    // against the same dongle on a PC will have in front of them, and a name
    // this table has never heard of must not hide them.
    if (release != nullptr)
      ESP_LOGI(TAG, "  a %s controller, Bluetooth %s", maker ? maker : "Bluetooth", release);
    else
      ESP_LOGI(TAG, "  a %s controller of an LMP version this does not name",
               maker ? maker : "Bluetooth");
    ESP_LOGI(TAG, "  manufacturer %u, LMP %u, HCI %u, revision %04x, subversion %04x",
             manufacturer, lmp_ver, hci_ver, hci_rev, lmp_subver);

    /* A Realtek reports its ROM's version until somebody downloads a patch
     * into it, so matching the table is the same statement as "no firmware
     * has been loaded". Worth saying out loud rather than leaving to be
     * discovered: Linux loads about thirty kilobytes into one of these before
     * it calls it a working controller, and this component loads nothing at
     * all. What that costs has never been measured here -- the previous run
     * of a TP-Link answered all of Bluedroid's startup in ROM mode -- so the
     * line says what is true and stops. */
    if (manufacturer == 93) {
      const char *part = realtek_rom_part(lmp_subver, hci_rev, hci_ver);
      if (part != nullptr) {
        ESP_LOGW(TAG, "  this is a %s running its ROM -- no firmware patch has been loaded "
                      "into it. Linux loads one; this component does not. Whether anything "
                      "you need depends on it is what the rest of this log says.", part);
      } else {
        ESP_LOGI(TAG, "  a Realtek reporting a version this component does not recognise, "
                      "which is what a patched controller looks like");
      }
      // One more command, and it is the maker's own. It costs nothing on a
      // Realtek and is never sent to anything else. Its answer is also what
      // chooses the patch, so it has to be asked before any of that.
      if (hci_ask(hport, intf, events, HCI_RTL_READ_ROM_VERSION, "Realtek Read ROM Version",
                  1500) >= 7) {
        const uint8_t rom_version = g_hci_evt[6];
        ESP_LOGI(TAG, "  Realtek ROM version %u", rom_version);
        if (part != nullptr && this->rtl_image_count_ > 0) {
          this->send_realtek_firmware_(hport, intf, events, rom_version);
        } else if (part != nullptr) {
          ESP_LOGW(TAG, "  no firmware was built into this panel, so this dongle stays on "
                        "its ROM. It will answer every command and reach nothing on the "
                        "air: see firmware: in the portall_bt documentation.");
        }
      }
    }
  }

  len = hci_ask(hport, intf, events, HCI_READ_BD_ADDR, "Read BD Address", 1500);
  if (len >= 12) {
    // Little-endian on the wire, printed the way everybody writes it.
    ESP_LOGI(TAG, "  address %02X:%02X:%02X:%02X:%02X:%02X", g_hci_evt[11], g_hci_evt[10],
             g_hci_evt[9], g_hci_evt[8], g_hci_evt[7], g_hci_evt[6]);
    // Kept, written the way it is printed: it is what says whether a dongle
    // that comes back is the one Bluetooth was started on.
    for (uint8_t i = 0; i < 6; i++)
      this->probed_addr_[i] = g_hci_evt[11 - i];
    this->probed_addr_ok_ = true;
  }

  len = hci_ask(hport, intf, events, HCI_READ_LOCAL_NAME, "Read Local Name", 1500);
  if (len > 6) {
    /* The field is 248 bytes and the specification says NUL-padded -- and a
     * TP-Link UB500 pads it with something else. A panel printed:
     *
     *     name "TP-Link UB5A Adapter????????????????"
     *
     * so the name is right and everything after its terminator is not text.
     * Trusting a device to terminate a fixed-width field is the same class of
     * assumption this component has already been caught by; the honest read is
     * to take the printable run and stop. Bounded at the field's own 248 as
     * well, in case a controller sends no terminator at all. */
    char name[249];
    size_t take = 0;
    while (take < sizeof(name) - 1 && 6 + take < (size_t) len) {
      const uint8_t c = g_hci_evt[6 + take];
      if (c < 0x20 || c > 0x7E)
        break;
      name[take++] = (char) c;
    }
    name[take] = 0;
    if (name[0] != 0) {
      ESP_LOGI(TAG, "  name \"%s\"", name);
    }
  }

  // And the thing this was all for: put the radio to work. An inquiry is
  // Bluetooth CLASSIC, which is precisely what the C6 on these panels cannot
  // do -- so a device heard here is a device no panel could have heard before.
  this->inquire_(hport, intf, events);

  // And then, if it was asked for, hand the whole dongle to a real host stack.
  // Last on purpose: everything above is this component reading the endpoint
  // for itself, and from here on the reader tasks own it.
  this->start_host_stack_(hport, intf, events, acl_in, acl_out);

  this->probing_ = false;
}

void PortallBT::dump_config() {
  ESP_LOGCONFIG(TAG, "Portall Bluetooth:");
  ESP_LOGCONFIG(TAG, "  Controller: %s", this->high_speed_ ? "high-speed" : "full-speed");
  ESP_LOGCONFIG(TAG, "  USB host: %s", this->started_ ? "running" : "NOT running");
#ifdef HCI_USB_IDF
  ESP_LOGCONFIG(TAG, "  USB driver: portall_bt's own, on ESP-IDF's USB Host Library (transport: idf,"
                     " never yet run on a board)");
#endif
  if (this->high_speed_) {
    // Worth saying on every boot rather than in documentation nobody reads:
    // this is the controller portall puts in device mode, so the two cannot
    // share it -- which is what portall's own `usb: false` is for.
    ESP_LOGCONFIG(TAG, "  This controller is the one portall uses for USB device mode.");
    ESP_LOGCONFIG(TAG, "  A panel fed over Wi-Fi shares it by setting usb: false under portall:");
  }
  if (this->hid_host_) {
    ESP_LOGCONFIG(TAG, "  Input devices: on, as \"%s\"", this->device_name_);
    uint8_t listed = 0;
    for (uint8_t i = 0; i < MAX_INPUTS; i++) {
      const InputDevice &d = this->inputs_[i];
      if (!d.used || !d.remembered)
        continue;
      ESP_LOGCONFIG(TAG, "    Remembered: %02X:%02X:%02X:%02X:%02X:%02X%s%s",
                    d.addr[0], d.addr[1], d.addr[2], d.addr[3], d.addr[4], d.addr[5],
                    d.name[0] != '\0' ? "  " : "", d.name);
      listed++;
    }
    if (listed == 0) {
      ESP_LOGCONFIG(TAG, "    Nothing paired yet. Run the portall_bt.pair action once.");
    } else {
      ESP_LOGCONFIG(TAG, "    %u of %u slot(s) used -- each is reconnected by address, never scanned for",
                    (unsigned) listed, (unsigned) MAX_INPUTS);
    }
  }
  if (this->a2dp_) {
    ESP_LOGCONFIG(TAG, "  Speaker: on, 44100 Hz 16-bit stereo (Bluedroid encodes the SBC)");
    if (this->remembered_.has_sink) {
      ESP_LOGCONFIG(TAG, "    Remembered: %02X:%02X:%02X:%02X:%02X:%02X",
                    this->remembered_.sink[0], this->remembered_.sink[1], this->remembered_.sink[2],
                    this->remembered_.sink[3], this->remembered_.sink[4], this->remembered_.sink[5]);
    } else {
      ESP_LOGCONFIG(TAG, "    Nothing paired yet. Run the portall_bt.pair action once.");
    }
    if (this->test_tone_hz_ != 0)
      ESP_LOGCONFIG(TAG, "    Test tone: %u Hz whenever nothing else is fed in", this->test_tone_hz_);
  }
  if (this->hid_host_ || this->a2dp_) {
    // Said here because it is the one surprise in this component's behaviour
    // and somebody reading a boot log is the person it will surprise.
    ESP_LOGCONFIG(TAG, "  Pairing runs an inquiry, which takes the Wi-Fi down while it lasts.");
    ESP_LOGCONFIG(TAG, "  Nothing else here ever scans: a remembered device is asked for by address.");
  }
  ESP_LOGCONFIG(TAG, "  The host supplies 5V: on the Tab5 that is the second PI4IOE5V6408,");
  ESP_LOGCONFIG(TAG, "  bit 3 (usb_5v_power), which this component does not touch.");
}

}  // namespace portall_bt
}  // namespace esphome

#endif  // USE_ESP32
