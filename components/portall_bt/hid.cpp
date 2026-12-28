// SPDX-License-Identifier: MIT
// Copyright (c) 2024-2026 youkorr
// Part of Portall: https://github.com/youkorr/esphome_esp-video
/* Bluetooth Classic HID host, and the memory that makes it usable.
 *
 * A gamepad and a remote control are the SAME feature, which is worth saying
 * once: both are Classic HID devices, both arrive here as input reports over
 * ACL, and the only difference is which buttons somebody presses. So this file
 * is the answer to a panel that wants a gamepad AND the answer to one that
 * wants arrow keys for a television interface, and neither has to wait for the
 * other.
 *
 * WHAT IS AND IS NOT DONE. This carries reports; it does not interpret them. A
 * HID report descriptor says which bit is which button and every device's is
 * different -- a guess at one, written with no device to try it against, would
 * be a mapping nobody could trust. So `on_hid_report` hands the bytes to the
 * YAML, `show_reports:` prints them, and the mapping is written afterwards with
 * a real device's own log in hand. That is the shape this project keeps
 * arriving at: report the boring thing first, decide afterwards.
 *
 * THE MEMORY, which was asked for in as many words, is in two halves and only
 * one of them is ours.
 *
 * Bluedroid keeps the LINK KEYS -- the cryptography of a pairing -- in NVS by
 * itself. Nothing here writes them, and they survive a restart untouched. What
 * it does not keep is which of the bonded addresses is a gamepad and which is
 * a speaker: `esp_bt_gap_get_bond_device_list` returns addresses and nothing
 * else. So the second half is one small record of our own, in ESPHome's
 * preferences, saying which address plays which part. Losing it costs a
 * reconnection; losing Bluedroid's costs the pairing.
 *
 * AND THE THIRD HALF, which is neither store: somebody has to ASK. Bluedroid
 * does not reconnect a bonded device on its own. On startup this reads its own
 * record and calls esp_bt_hid_host_connect, then again on a backoff while the
 * device is away -- and that is what makes the whole thing quiet, because a
 * connection by address needs NO INQUIRY. An inquiry sweeps the whole 2.4 GHz
 * band at full power and was measured, twice, taking this board's Wi-Fi down
 * for exactly as long as it ran. Remembering the device and not killing the
 * picture are therefore the same piece of work, which is the nicest thing
 * about this design and the reason `pair()` is an action somebody invokes
 * rather than anything that happens by itself.
 *
 * ONE CONFIGURATION TRAP, and it is Espressif's default rather than ours:
 * BT_HID_REMOVE_DEVICE_BONDING_ENABLED defaults to y, which throws the bonding
 * away when a device asks for a "virtual cable unplug". That is what the HID
 * specification asks for and it is also a device unpairing itself, which from
 * the sofa is a gamepad that has forgotten the panel. The schema turns it off,
 * and says so.
 */

#include "portall_bt.h"

#ifdef USE_ESP32

#include "esphome/core/log.h"
#include "esphome/core/hal.h"
#include "esphome/core/helpers.h"

#include <cstring>

#ifdef CONFIG_BT_BLUEDROID_ENABLED
#include "esp_bt_defs.h"
#include "esp_bt_device.h"
#include "esp_gap_bt_api.h"
#ifdef CONFIG_BT_HID_HOST_ENABLED
#include "esp_hidh_api.h"
#endif
#ifdef CONFIG_BT_A2DP_ENABLE
#include "esp_a2dp_api.h"
#endif
#endif

namespace esphome {
namespace portall_bt {

static const char *const TAG = "portall_bt";

// How long to leave between attempts at a device that is not answering, and
// the ceiling it grows to. Two seconds is quick enough that switching a gamepad
// on feels immediate; a minute is slow enough that a gamepad left in a drawer
// costs nothing at all.
//
// OUTSIDE the Bluedroid guard on purpose: on_hid_ready and on_hid_closed are
// public and unguarded -- they are the C callbacks' way in -- so anything they
// touch has to exist in every configuration. Putting these behind the guard
// compiled two ways out of three and failed the third, which is exactly what
// tools/checkbt.py's `host_stack: none` pass is for.
static constexpr uint32_t RECONNECT_FIRST_MS = 2000;
static constexpr uint32_t RECONNECT_MAX_MS = 60000;

static uint32_t now_ms_() { return millis(); }

static void say_addr(char *out, const uint8_t *addr) {
  snprintf(out, 18, "%02X:%02X:%02X:%02X:%02X:%02X", addr[0], addr[1], addr[2], addr[3], addr[4], addr[5]);
}

static bool addr_set(const uint8_t *addr) {
  for (uint8_t i = 0; i < 6; i++) {
    if (addr[i] != 0)
      return true;
  }
  return false;
}

#ifdef CONFIG_BT_BLUEDROID_ENABLED

// The one instance, for callbacks that are plain C with no context argument.
// A second dongle would need a second USB host controller and a second
// Bluedroid, neither of which exists.
static PortallBT *g_bt = nullptr;

// ---------------------------------------------------------------------------
// GAP: pairing, and what comes back from an inquiry
// ---------------------------------------------------------------------------

static void gap_cb(esp_bt_gap_cb_event_t event, esp_bt_gap_cb_param_t *param) {
  if (g_bt == nullptr)
    return;
  char addr[18];

  switch (event) {
    case ESP_BT_GAP_DISC_RES_EVT: {
      // Only ever reached during pair(), because nothing else here inquires.
      // This pulls the two fields out of the property list and hands them
      // over; what to DO with the device is heard_device(), which is a member
      // so that a test can drive it.
      uint32_t cod = 0;
      const char *name = nullptr;
      for (int i = 0; i < param->disc_res.num_prop; i++) {
        const esp_bt_gap_dev_prop_t &prop = param->disc_res.prop[i];
        if (prop.type == ESP_BT_GAP_DEV_PROP_COD && prop.len >= (int) sizeof(uint32_t))
          cod = *(uint32_t *) prop.val;
        else if (prop.type == ESP_BT_GAP_DEV_PROP_BDNAME)
          name = (const char *) prop.val;
      }
      g_bt->heard_device(param->disc_res.bda, cod, name);
      break;
    }

    case ESP_BT_GAP_DISC_STATE_CHANGED_EVT:
      if (param->disc_st_chg.state == ESP_BT_GAP_DISCOVERY_STOPPED)
        g_bt->scan_stopped();
      break;

    case ESP_BT_GAP_AUTH_CMPL_EVT:
#ifdef USE_PORTALL_CARPLAY_WIRE
      if (g_bt->accessory_discovery_active()) {
        g_bt->accessory_auth_result(param->auth_cmpl.bda, param->auth_cmpl.stat == ESP_BT_STATUS_SUCCESS,
                                    static_cast<int>(param->auth_cmpl.stat));
        break;
      }
#endif
      say_addr(addr, param->auth_cmpl.bda);
      if (param->auth_cmpl.stat == ESP_BT_STATUS_SUCCESS) {
        ESP_LOGI(TAG, "paired with %s \"%s\" -- Bluedroid has the link key in NVS now", addr,
                 (const char *) param->auth_cmpl.device_name);
        // Free: this event carries the name and it was being logged and
        // dropped, which is why the entity could only ever show a MAC.
        g_bt->note_remote_name(param->auth_cmpl.bda,
                               (const char *) param->auth_cmpl.device_name);
      } else {
        ESP_LOGW(TAG, "pairing with %s failed (status %d)", addr, (int) param->auth_cmpl.stat);
      }
      break;

    case ESP_BT_GAP_READ_REMOTE_NAME_EVT:
      // Asked for when a device connects, because a RECONNECT does not pair
      // and ESP_HIDH_OPEN_EVT carries no name at all. A failure is not worth a
      // line: the entity falls back to the address, which is what it showed
      // before any of this existed.
      if (param->read_rmt_name.stat == ESP_BT_STATUS_SUCCESS)
        g_bt->note_remote_name(param->read_rmt_name.bda,
                               (const char *) param->read_rmt_name.rmt_name);
      break;

    case ESP_BT_GAP_PIN_REQ_EVT: {
      // A device old enough to want a PIN rather than Secure Simple Pairing.
      // 0000 is what every gamepad and remote that asks for one uses, and a
      // panel has no keyboard to type another with.
#ifdef USE_PORTALL_CARPLAY_WIRE
      if (g_bt->accessory_reject_pin(param->pin_req.bda)) break;
#endif
      say_addr(addr, param->pin_req.bda);
      ESP_LOGI(TAG, "%s asked for a PIN; answering 0000", addr);
      esp_bt_pin_code_t pin = {'0', '0', '0', '0'};
      esp_bt_gap_pin_reply(param->pin_req.bda, true, 4, pin);
      break;
    }

    case ESP_BT_GAP_CFM_REQ_EVT:
      // Secure Simple Pairing wants a yes. With no screen and no buttons this
      // panel declares NoInputNoOutput, so the comparison is not shown to
      // anybody and accepting is the whole of the protocol's "just works".
#ifdef USE_PORTALL_CARPLAY_WIRE
      if (g_bt->accessory_ssp_request(param->cfm_req.bda, false, param->cfm_req.num_val))
        break;
#endif
      esp_bt_gap_ssp_confirm_reply(param->cfm_req.bda, true);
      break;

#ifdef USE_PORTALL_CARPLAY_WIRE
    case ESP_BT_GAP_REMOVE_BOND_DEV_COMPLETE_EVT:
      g_bt->accessory_forget_result(param->remove_bond_dev_cmpl.bda,
                                   param->remove_bond_dev_cmpl.status == ESP_BT_STATUS_SUCCESS,
                                   static_cast<int>(param->remove_bond_dev_cmpl.status));
      break;
    case ESP_BT_GAP_KEY_REQ_EVT:
      g_bt->accessory_ssp_request(param->key_req.bda, true, 0);
      break;
    case ESP_BT_GAP_KEY_NOTIF_EVT:
      ESP_LOGI(TAG, "SSP passkey notification (value not logged)");
      break;
    case ESP_BT_GAP_CONFIG_EIR_DATA_EVT:
      ESP_LOGI(TAG, "EIR configuration callback: status=%d types=%u",
               static_cast<int>(param->config_eir_data.stat),
               static_cast<unsigned>(param->config_eir_data.eir_type_num));
      break;
#endif
    default:
      break;
  }
}

// ---------------------------------------------------------------------------
// HID host
// ---------------------------------------------------------------------------

#ifdef CONFIG_BT_HID_HOST_ENABLED

static void hid_cb(esp_hidh_cb_event_t event, esp_hidh_cb_param_t *param) {
  if (g_bt == nullptr)
    return;
  switch (event) {
    case ESP_HIDH_INIT_EVT:
      ESP_LOGI(TAG, "HID host ready");
      g_bt->on_hid_ready();
      break;
    case ESP_HIDH_OPEN_EVT:
      if (param->open.status == ESP_HIDH_OK) {
        g_bt->on_hid_open(param->open.bd_addr, param->open.handle);
      } else {
        /* A page that never opened is reported here too, and with several
           devices that matters: -1 says "some attempt failed" and touches no
           slot, where a bare close would have hung up whichever device the
           single-slot version happened to be holding. */
        g_bt->on_hid_closed(-1);
      }
      break;
    case ESP_HIDH_CLOSE_EVT:
      g_bt->on_hid_closed((int) param->close.handle);
      break;
    case ESP_HIDH_DATA_IND_EVT:
      g_bt->on_hid_report(param->data_ind.data, param->data_ind.len,
                          param->data_ind.handle);
      break;
    /* THE DEVICE SAYING WHERE ITS OWN BUTTONS ARE.
     *
     * Bluedroid reads the report descriptor out of the device's SDP record
     * and hands it over whole, with the vendor and product ids beside it. It
     * was going unread for the whole life of this component, while keys.cpp
     * carried byte offsets somebody had measured off one controller -- and a
     * panel proved two of those three wrong. This event is the answer to
     * "handle every device", and it was already arriving. */
    case ESP_HIDH_GET_DSCP_EVT:
      g_bt->on_hid_descriptor(param->dscp.dsc_list, param->dscp.dl_len,
                              param->dscp.vendor_id, param->dscp.product_id,
                              param->dscp.handle);
      break;
    default:
      break;
  }
}

#endif  // CONFIG_BT_HID_HOST_ENABLED
#endif  // CONFIG_BT_BLUEDROID_ENABLED

// ---------------------------------------------------------------------------
// The component's own half
// ---------------------------------------------------------------------------

void PortallBT::load_remembered_() {
  this->remembered_pref_ = global_preferences->make_preference<Remembered>(fnv1_hash("portall_bt_devices"));
  if (!this->remembered_pref_.load(&this->remembered_)) {
    this->remembered_ = Remembered{};
  }

  /* THE INPUT LIST IS ITS OWN RECORD, under its own key, because an ESPHome
     preference is found by a hash AND a size: growing `Remembered` to hold
     four addresses would have made every panel that has ever paired forget
     what it is paired to, speaker included. */
  this->inputs_pref_ =
      global_preferences->make_preference<RememberedInputs>(fnv1_hash("portall_bt_inputs"));
  const bool had_list = this->inputs_pref_.load(&this->remembered_inputs_);
  if (!had_list) {
    this->remembered_inputs_ = RememberedInputs{};
    /* A panel upgrading from the single-slot version has its device in the
       OLD record and nothing in the new one. Carried across once, here, so
       nobody has to re-pair a gamepad because the firmware learned to hold
       four of them. */
    if (this->remembered_.has_hid) {
      memcpy(this->remembered_inputs_.addr[0], this->remembered_.hid, 6);
      this->remembered_inputs_.count = 1;
      this->inputs_pref_.save(&this->remembered_inputs_);
    }
  }
  if (this->remembered_inputs_.count > MAX_INPUTS)
    this->remembered_inputs_.count = MAX_INPUTS;

  /* THE SPEAKERS LIST, carried across from the single speaker a board
     remembered before it existed. */
  this->sinks_pref_ =
      global_preferences->make_preference<RememberedSinks>(fnv1_hash("portall_bt_sinks"));
  if (!this->sinks_pref_.load(&this->remembered_sinks_)) {
    this->remembered_sinks_ = RememberedSinks{};
    if (this->remembered_.has_sink) {
      memcpy(this->remembered_sinks_.addr[0], this->remembered_.sink, 6);
      this->remembered_sinks_.count = 1;
      this->sinks_pref_.save(&this->remembered_sinks_);
    }
  }
  if (this->remembered_sinks_.count > MAX_SINKS)
    this->remembered_sinks_.count = MAX_SINKS;

  // The live table starts as the remembered one: away, but paged for.
  for (uint8_t i = 0; i < this->remembered_inputs_.count; i++) {
    memcpy(this->inputs_[i].addr, this->remembered_inputs_.addr[i], 6);
    this->inputs_[i].used = true;
    this->inputs_[i].remembered = true;
  }
}

void PortallBT::save_inputs_() {
#ifdef CONFIG_BT_BLUEDROID_ENABLED
  RememberedInputs next{};
  for (uint8_t i = 0; i < MAX_INPUTS; i++) {
    if (!this->inputs_[i].used || !this->inputs_[i].remembered)
      continue;
    memcpy(next.addr[next.count], this->inputs_[i].addr, 6);
    next.count++;
  }
  if (memcmp(&next, &this->remembered_inputs_, sizeof(next)) != 0) {
    this->remembered_inputs_ = next;
    this->inputs_pref_.save(&this->remembered_inputs_);
  }

  /* AND THE OLD RECORD IS KEPT AS A MIRROR OF THE FIRST SLOT. Nothing here
     reads it any more, but a firmware rolled back to the single-device build
     does, and leaving it pointing at a device that has since been forgotten
     would have that build page an address with no key behind it for ever. */
  const bool has = next.count > 0;
  if (this->remembered_.has_hid != has ||
      (has && memcmp(this->remembered_.hid, next.addr[0], 6) != 0)) {
    this->remembered_.has_hid = has;
    memset(this->remembered_.hid, 0, 6);
    if (has)
      memcpy(this->remembered_.hid, next.addr[0], 6);
    this->remembered_pref_.save(&this->remembered_);
  }
#endif
}

int8_t PortallBT::slot_for_addr_(const uint8_t *addr) const {
  for (uint8_t i = 0; i < MAX_INPUTS; i++)
    if (this->inputs_[i].used && memcmp(this->inputs_[i].addr, addr, 6) == 0)
      return (int8_t) i;
  return -1;
}

int8_t PortallBT::slot_for_handle_(uint8_t handle) const {
  for (uint8_t i = 0; i < MAX_INPUTS; i++)
    if (this->inputs_[i].used && this->inputs_[i].open && this->inputs_[i].handle == handle)
      return (int8_t) i;
  return -1;
}

int8_t PortallBT::route_(uint8_t handle) const {
  const int8_t by_handle = this->slot_for_handle_(handle);
  if (by_handle >= 0)
    return by_handle;
  int8_t only = -1;
  for (uint8_t i = 0; i < MAX_INPUTS; i++) {
    if (!this->inputs_[i].open)
      continue;
    if (only >= 0)
      return -1;  // Several open and none of them claims it: nowhere.
    only = (int8_t) i;
  }
  return only >= 0 ? only : (int8_t) 0;
}

bool PortallBT::any_input_open_() const {
  for (uint8_t i = 0; i < MAX_INPUTS; i++)
    if (this->inputs_[i].open)
      return true;
  return false;
}

bool PortallBT::remembered_input_(const uint8_t *addr) const {
  const int8_t slot = this->slot_for_addr_(addr);
  return slot >= 0 && this->inputs_[slot].remembered;
}

int8_t PortallBT::claim_slot_(const uint8_t *addr) {
  int8_t slot = this->slot_for_addr_(addr);
  if (slot >= 0)
    return slot;
  for (uint8_t i = 0; i < MAX_INPUTS; i++) {
    if (this->inputs_[i].used)
      continue;
    this->inputs_[i] = InputDevice{};
    memcpy(this->inputs_[i].addr, addr, 6);
    this->inputs_[i].used = true;
    return (int8_t) i;
  }
  return -1;
}

void PortallBT::reset_decode_(InputDevice &d) {
  d.dpad = 0xFF;
  d.buttons = 0;
  d.said = 0;
  d.consumer = 0;
  d.consumer_bits = 0;
  memset(d.consumer_held, 0, sizeof(d.consumer_held));
  // A device that has just come back has not said how full it is yet.
  d.battery = -1;
  memset(d.axis, 0, sizeof(d.axis));
  memset(d.axis_dir, 0, sizeof(d.axis_dir));
  /* Not live until centred again: a controller that has just come back has
     not told this panel where its sticks are. */
  d.axis_live = 0;
  d.said_no_descriptor = false;
  memset(d.held, 0, sizeof(d.held));
}

HidReportMap *PortallBT::map_() {
  InputDevice &d = this->dev_();
  if (d.map == nullptr) {
    d.map = new (std::nothrow) HidReportMap();
    if (d.map == nullptr)
      ESP_LOGW(TAG, "no room for this device's report map, so its buttons are "
                    "read as a plain keyboard or not at all");
  }
  return d.map;
}

void PortallBT::remember_hid_(const uint8_t *addr) {
#ifdef CONFIG_BT_BLUEDROID_ENABLED
  char text[18];
  say_addr(text, addr);
  const int8_t slot = this->claim_slot_(addr);
  if (slot < 0) {
    /* EVERY SLOT TAKEN. The device stays connected for this session -- its
       buttons work -- and it is simply not paged for after a restart. Said
       out loud with the way out named, because silently replacing one of the
       devices somebody already paired is the quiet loss this component is
       written to avoid. */
    ESP_LOGW(TAG,
             "%s is connected, but this panel already holds %u input device(s) "
             "and has no slot for it -- its buttons are NOT decoded and it "
             "will not be asked for again after a restart. "
             "portall_bt.forget_input clears the list.",
             text, (unsigned) MAX_INPUTS);
    return;
  }
  if (this->inputs_[slot].remembered)
    return;  // Already ours; writing it again would spend a flash erase.
  this->inputs_[slot].remembered = true;
  this->save_inputs_();
  ESP_LOGI(TAG, "remembering %s as one of this panel's input devices", text);
#else
  (void) addr;
#endif
}

void PortallBT::start_profiles_() {
#ifdef CONFIG_BT_BLUEDROID_ENABLED
  if (this->profiles_up_)
    return;
  g_bt = this;
  this->load_remembered_();

  esp_bt_gap_register_callback(gap_cb);
  esp_bt_gap_set_device_name(this->device_name_);

  // NoInputNoOutput, because that is the truth: this panel has no keypad to
  // type a passkey on and nowhere to show one. Claiming otherwise makes a
  // remote device ask a question nobody can answer.
  esp_bt_io_cap_t iocap = ESP_BT_IO_CAP_NONE;
  esp_bt_gap_set_security_param(ESP_BT_SP_IOCAP_MODE, &iocap, sizeof(iocap));

  // CONNECTABLE and NOT discoverable, and both halves are deliberate. A gamepad
  // that has been paired pages the host itself when somebody presses its
  // button, so the panel has to be reachable -- that is the connectable half,
  // and it is free. Discoverable is the half that costs: it puts this board in
  // every phone's Bluetooth list for ever, for the sake of a pairing that
  // happens once. pair() is where that is turned on, for as long as it runs.
  esp_bt_gap_set_scan_mode(ESP_BT_CONNECTABLE, ESP_BT_NON_DISCOVERABLE);

  const int bonded = esp_bt_gap_get_bond_device_num();
  ESP_LOGI(TAG, "Bluedroid remembers %d paired device(s) from NVS", bonded);
  if (bonded > 0) {
    esp_bd_addr_t list[8];
    int count = bonded < 8 ? bonded : 8;
    if (esp_bt_gap_get_bond_device_list(&count, list) == ESP_OK) {
      char text[18];
      for (int i = 0; i < count; i++) {
        say_addr(text, list[i]);
        const bool ours = this->remembered_input_(list[i]);
        ESP_LOGI(TAG, "  %s%s", text, ours ? "  (this panel's input device)" : "");
      }
    }
  }

#ifdef CONFIG_BT_HID_HOST_ENABLED
  if (this->hid_host_) {
    esp_bt_hid_host_register_callback(hid_cb);
    const esp_err_t err = esp_bt_hid_host_init();
    if (err != ESP_OK)
      ESP_LOGW(TAG, "HID host would not start (%d); the stack is up but nothing will pair", (int) err);
  }
#else
  if (this->hid_host_)
    ESP_LOGE(TAG, "hid: true was asked for and CONFIG_BT_HID_HOST_ENABLED is not set");
#endif

  this->start_a2dp_();

  this->profiles_up_ = true;
#endif
}

void PortallBT::on_hid_ready() {
  // Only now is there anything to connect WITH. Asking before the profile has
  // initialised is the same mistake as reading an endpoint before the reader
  // task exists, which this component already paid for once.
  this->reconnect_due_ms_ = now_ms_();
  this->reconnect_backoff_ms_ = RECONNECT_FIRST_MS;
}

void PortallBT::on_hid_open(const uint8_t *addr, uint8_t handle) {
#ifdef CONFIG_BT_BLUEDROID_ENABLED
  char text[18];
  say_addr(text, addr);
  ESP_LOGI(TAG, "input device %s is connected", text);
  this->reconnect_backoff_ms_ = RECONNECT_FIRST_MS;
  // remember_hid_ is what claims the slot, so it comes first -- and the name
  // is filed by ADDRESS against a slot, so asking before there is one to put
  // the answer in would throw it away.
  this->remember_hid_(addr);
  const int8_t slot = this->slot_for_addr_(addr);
  if (slot >= 0) {
    this->inputs_[slot].open = true;
    this->inputs_[slot].handle = handle;
    // A device that has just come back is not still holding what it was.
    reset_decode_(this->inputs_[slot]);
  }
  this->ask_remote_name_(addr);
#else
  (void) addr;
  (void) handle;
#endif
}

void PortallBT::on_hid_closed(int handle) {
  /* WHICH device went away, which with several of them is the whole of it.
     -1 is a page that never opened: it says nothing about any live link, so
     it must not hang one up -- and it is also the case that used to reset the
     backoff on its own failures, which a panel's log caught (see the long
     note in a2dp.cpp's on_a2dp_closed). */
  const int8_t slot = handle < 0 ? (int8_t) -1 : this->slot_for_handle_((uint8_t) handle);
  if (slot < 0)
    return;

  char text[18];
  say_addr(text, this->inputs_[slot].addr);
  ESP_LOGI(TAG, "input device %s disconnected; it will be asked for again by address, with no scan",
           text);
  this->inputs_[slot].open = false;
  this->inputs_[slot].handle = 0;
  /* A slot held by a device this panel never had room to remember is freed
     the moment it hangs up, so the next device to arrive has somewhere to go
     rather than inheriting somebody else's decode state. */
  if (!this->inputs_[slot].remembered)
    this->inputs_[slot] = InputDevice{};

  // Straight back to the short interval: a device that has just been switched
  // off is the one most likely to be switched on again in a moment.
  this->reconnect_backoff_ms_ = RECONNECT_FIRST_MS;
  this->reconnect_due_ms_ = now_ms_() + RECONNECT_FIRST_MS;
}

void PortallBT::on_hid_report(const uint8_t *data, uint16_t len, uint8_t handle) {
  // When full this loses the OLDEST -- see NewestRing in the header: the last
  // report of a press is the release, and a release that never arrives leaves
  // a button held down for ever.
  HidReport report{};
  report.handle = handle;
  report.len = (uint8_t) (len > sizeof(report.data) ? sizeof(report.data) : len);
  memcpy(report.data, data, report.len);
  this->reports_.push(report);
}

void PortallBT::on_hid_descriptor(const uint8_t *desc, uint16_t len, uint16_t vendor,
                                  uint16_t product, uint8_t handle) {
  /* Copied here and parsed in loop(), because this runs on Bluedroid's task
     and the parsed map is read on ESPHome's. Nothing is logged from here for
     the same reason. */
  if (desc == nullptr || len == 0)
    return;
  const uint8_t next = (uint8_t) ((this->pending_desc_head_ + 1) % MAX_INPUTS);
  if (next == this->pending_desc_tail_)
    return;  // Cannot happen with one descriptor per connected device.
  PendingDesc &p = this->pending_desc_[this->pending_desc_head_];
  p.len = len > MAX_DESC ? MAX_DESC : len;
  p.declared = len;
  memcpy(p.bytes, desc, p.len);
  p.vendor = vendor;
  p.product = product;
  p.handle = handle;
  this->pending_desc_head_ = next;
}

void PortallBT::drain_reports_() {
  while (this->pending_desc_tail_ != this->pending_desc_head_) {
    const PendingDesc &p = this->pending_desc_[this->pending_desc_tail_];
    const int8_t slot = this->route_(p.handle);
    if (slot >= 0) {
      this->cur_input_ = (uint8_t) slot;
      this->feed_hid_descriptor(p.bytes, p.len, p.vendor, p.product, p.declared);
    }
    this->pending_desc_tail_ = (uint8_t) ((this->pending_desc_tail_ + 1) % MAX_INPUTS);
  }
  HidReport slot{};
  while (this->reports_.pop(slot)) {
    /* WHICH DEVICE SENT THIS, before a byte of it is decoded. Everything
       keys.cpp reads -- the map, the hat, the buttons, the six keycodes still
       held -- belongs to one device, and reading a second controller's report
       against the first one's descriptor is the confidently-wrong answer this
       whole path was rewritten to stop giving. */
    const int8_t routed = this->route_(slot.handle);
    if (routed >= 0)
      this->cur_input_ = (uint8_t) routed;
    std::vector<uint8_t> bytes(slot.data, slot.data + slot.len);
    if (this->show_reports_) {
      /* What every mapping has to be written against, and there is no way to
       * guess it: a report descriptor differs per device, so the bytes are
       * the specification.
       *
       * ONLY WHEN THEY CHANGE. A controller at rest repeats one report about
       * a hundred times a second, so printing every one buries the handful of
       * lines somebody is hunting for under thousands that say nothing -- and
       * this option exists precisely for somebody who is hunting. A change IS
       * the press, so the filter and the question are the same thing. */
      const bool same = slot.len == this->last_shown_len_ &&
                        memcmp(slot.data, this->last_shown_, slot.len) == 0;
      if (same) {
        if (this->shown_repeats_ < 0xFFFF)
          this->shown_repeats_++;
      } else {
        char hex[3 * sizeof(slot.data) + 1];
        size_t at = 0;
        for (uint8_t i = 0; i < slot.len && at + 3 < sizeof(hex); i++)
          at += (size_t) snprintf(hex + at, sizeof(hex) - at, "%02x ", slot.data[i]);
        hex[at] = '\0';

        /* And WHICH bytes moved, because that is the answer rather than the
           raw material for it: comparing two 33-byte lines by eye is what
           this is here to save. A press usually moves one byte, and that byte
           with its bits is the mapping. */
        char moved[96];
        size_t at2 = 0;
        moved[0] = '\0';
        if (this->last_shown_len_ == slot.len) {
          for (uint8_t i = 0; i < slot.len && at2 + 24 < sizeof(moved); i++) {
            if (slot.data[i] == this->last_shown_[i])
              continue;
            at2 += (size_t) snprintf(moved + at2, sizeof(moved) - at2,
                                     "%sbyte %u %02x->%02x", at2 == 0 ? "" : ", ",
                                     (unsigned) i, this->last_shown_[i], slot.data[i]);
          }
        }

        if (this->shown_repeats_ != 0) {
          ESP_LOGI(TAG, "  (the one before repeated %u times)",
                   (unsigned) this->shown_repeats_);
          this->shown_repeats_ = 0;
        }
        ESP_LOGI(TAG, "report, %u bytes: %s%s%s", (unsigned) slot.len, hex,
                 moved[0] != '\0' ? " -- changed: " : "", moved);
        memcpy(this->last_shown_, slot.data, slot.len);
        this->last_shown_len_ = slot.len;
      }
    }
    for (auto *trigger : this->hid_report_triggers_)
      trigger->trigger(bytes);
    /* A keyboard or a television remote speaking HID. keys.cpp decides
       whether these bytes are a boot-protocol keyboard report at all, and
       says out loud what it made of them; a gamepad is not covered and does
       not pretend to be. */
    if (routed >= 0)
      this->feed_hid_keys(slot.data, slot.len);
  }
  const uint32_t lost = this->reports_.take_lost();
  if (lost != 0) {
    ESP_LOGW(TAG, "%u input report(s) dropped -- the loop is not keeping up with the device",
             (unsigned) lost);
  }
}

void PortallBT::reconnect_tick_() {
#ifdef CONFIG_BT_BLUEDROID_ENABLED
#ifdef USE_PORTALL_CARPLAY_WIRE
  if (!this->profiles_up_ || this->bt_off_ || this->accessory_discovery_.load())
#else
  if (!this->profiles_up_ || this->bt_off_)
#endif
    return;
  const uint32_t at = now_ms_();
  if ((int32_t) (at - this->reconnect_due_ms_) < 0 || this->reconnect_backoff_ms_ == 0)
    return;

  // Both profiles ride one clock, because both are the same act: a connection
  // BY ADDRESS, which runs no inquiry. Whichever of them is away gets asked.
  this->a2dp_reconnect_();
  this->hid_reconnect_();

  this->reconnect_backoff_ms_ = this->reconnect_backoff_ms_ * 2 > RECONNECT_MAX_MS
                                    ? RECONNECT_MAX_MS
                                    : this->reconnect_backoff_ms_ * 2;
  this->reconnect_due_ms_ = at + this->reconnect_backoff_ms_;
#endif
}

void PortallBT::hid_reconnect_() {
#if defined(CONFIG_BT_BLUEDROID_ENABLED) && defined(CONFIG_BT_HID_HOST_ENABLED)
  if (!this->hid_host_ || !this->profiles_up_)
    return;

  /* ONE DEVICE PER TICK, taking turns, and that is arithmetic rather than
     tidiness. A page's own timeout is 5.12 s by default, so four of them sent
     together are four overlapping pages -- which is precisely the shape this
     component already had to fix once, where a panel paged without pause and
     starved the inquiry somebody was trying to pair with. */
  for (uint8_t tried = 0; tried < MAX_INPUTS; tried++) {
    const uint8_t i = (uint8_t) ((this->reconnect_next_ + tried) % MAX_INPUTS);
    InputDevice &d = this->inputs_[i];
    if (!d.used || !d.remembered || d.open || !addr_set(d.addr))
      continue;
    char text[18];
    say_addr(text, d.addr);
    ESP_LOGD(TAG, "asking %s to connect (no scan, by address)", text);
    esp_bt_hid_host_connect(d.addr);
    this->reconnect_next_ = (uint8_t) ((i + 1) % MAX_INPUTS);
    return;
  }
#endif
}

/* WHETHER AN AUDIO/VIDEO DEVICE CAN PLAY WHAT THIS PANEL SENDS IT.
 *
 * Audio/Video as a major class says nothing about which end of a stream a
 * device is. Reported from a panel whose every Pair press walked off to
 * 00:04:4B:AA:79:3E, class 280424 -- an NVIDIA Shield TV (00:04:4B is
 * NVIDIA's), minor 9, "Set-top box", with the Capturing service bit and not
 * Rendering. It is an A2DP SOURCE. The scan stopped on it, A2DP refused it
 * (BTA_AV_OPEN_EVT::FAILED), and the speaker somebody was holding in pairing
 * mode never got a turn.
 *
 * The Bluetooth assigned numbers say which minors are things that make
 * sound: wearable headset 1, hands-free 2, loudspeaker 5, headphones 6,
 * portable audio 7, car audio 8, HiFi 10, video display and loudspeaker 15.
 * An uncategorised one (0) counts only if it carries the RENDERING service
 * bit (bit 18), which is what a sink sets. The UGREEN car receiver this was
 * proved against is 240404: Rendering, minor 1. */
static bool plays_sound(uint32_t cod, uint32_t minor) {
  switch (minor) {
    case 1: case 2: case 5: case 6: case 7: case 8: case 10: case 15:
      return true;
    case 0:
      return (cod & 0x040000) != 0;
    default:
      return false;
  }
}

void PortallBT::heard_device(const uint8_t *addr, uint32_t cod, const char *name) {
#ifdef CONFIG_BT_BLUEDROID_ENABLED
  char text[18];
  say_addr(text, addr);
  const uint32_t major = esp_bt_gap_get_cod_major_dev(cod);
  // Bits 2-7 of the Class of Device, whose meaning depends on the major
  // class above. Within AUDIO/VIDEO, 0x12 is Gaming/Toy -- a gamepad
  // with a headphone jack, not a speaker.
  const uint32_t minor = (cod >> 2) & 0x3F;
  this->heard_++;
  ESP_LOGI(TAG, "  heard %s  class %06X  major %u minor %u%s%s", text, (unsigned) cod,
           (unsigned) major, (unsigned) minor, name != nullptr ? "  " : "",
           name != nullptr ? name : "");

  // One device per scan: the cancel is already on its way, and a second
  // taken device would be a second connection asked for on top of the first.
  if (this->pair_took_) {
    ESP_LOGD(TAG, "  a device was already chosen in this scan -- passing over this one");
    return;
  }

  /* A DEVICE THIS PANEL ALREADY HAS IS NOT WHAT PAIRING IS FOR, and taking it
   * is what made adding a second device so hard.
   *
   * Reported as "pour faire un appareillage c'est contraignant je suis
   * obliger d'appuis sur forget meme si il y a 0 paire". The scan stops at the
   * FIRST device of a wanted kind, and the devices most likely to answer
   * quickly are the ones already in the room and already paired -- so every
   * Pair run walked off to the speaker that was already working, announced
   * success, and the new remote never got a turn. The only way through was to
   * Forget everything first, which is exactly what was being reported.
   *
   * So Pair means ADD. Replacing a device that is already here is what the
   * Forget buttons are for, and the line below names the right one rather
   * than leaving somebody to work it out. */
  bool known_speaker = false;
  (void) known_speaker;
#ifdef CONFIG_BT_A2DP_ENABLE
  known_speaker = (this->remembered_.has_sink && memcmp(addr, this->remembered_.sink, 6) == 0) ||
                  this->sink_slot_(addr) >= 0;
#endif
  const bool known_input = this->remembered_input_(addr);
  if (known_speaker || known_input) {
    this->skipped_known_++;
    ESP_LOGI(TAG,
             "  this panel already has %s -- skipping it, because pairing is for adding "
             "something new. To replace it, press %s first.",
             known_speaker ? "that speaker" : "that input device",
             known_speaker ? "Forget Bluetooth speaker" : "Forget Bluetooth controllers");
    return;
  }

  // PERIPHERAL is tested FIRST. A gamepad, a keyboard, a mouse or a
  // remote all say PERIPHERAL, and that answer is unambiguous -- so it
  // takes priority over the AUDIO/VIDEO check below. Putting audio first
  // is what let a controller with a headphone jack (NVIDIA Shield, among
  // others) be mistaken for a speaker: it reports AUDIO/VIDEO because of
  // the jack, and `wants_speaker()` was tested before the minor class
  // could say otherwise.
  const bool sink = plays_sound(cod, minor);
  const bool wanted = (major == ESP_BT_COD_MAJOR_DEV_PERIPHERAL && this->wants_input()) ||
                      (major == ESP_BT_COD_MAJOR_DEV_AV && minor == 0x12 && this->wants_input()) ||
                      (major == ESP_BT_COD_MAJOR_DEV_AV && sink && this->wants_speaker());
  if (wanted) {
    memcpy(this->pair_target_, addr, 6);
    this->pair_took_ = true;
    this->pair_as_speaker_ = major == ESP_BT_COD_MAJOR_DEV_AV && minor != 0x12;
  }
  if (major == ESP_BT_COD_MAJOR_DEV_PERIPHERAL && this->wants_input()) {
    ESP_LOGI(TAG, "  that is an input device -- stopping the scan, then pairing with it");
    esp_bt_gap_cancel_discovery();
  } else if (major == ESP_BT_COD_MAJOR_DEV_AV && minor == 0x12 && this->wants_input()) {
    // Gaming/Toy within Audio/Video: a gamepad that reports audio
    // capabilities because it carries a headphone jack or a microphone.
    // The NVIDIA Shield controller is one. Pairing it via A2DP makes the
    // panel stream audio to a thumbstick and ignore its buttons, which is
    // the fault this block exists to prevent.
    ESP_LOGI(TAG, "  that is a gaming device (A/V class, minor 0x12) -- pairing as input");
    esp_bt_gap_cancel_discovery();
  } else if (major == ESP_BT_COD_MAJOR_DEV_AV && sink && this->wants_speaker()) {
    ESP_LOGI(TAG, "  that is a speaker -- stopping the scan, then pairing with it");
    esp_bt_gap_cancel_discovery();
  } else if (major == ESP_BT_COD_MAJOR_DEV_AV && minor != 0x12 && !sink) {
    // Said, and the scan goes on: nothing is cancelled, so a speaker further
    // down the list still gets its turn.
    ESP_LOGI(TAG, "  that is an audio/video device that does not play sound (minor %u: a TV "
                  "box, a camera, a microphone...) -- passing over it, the scan goes on",
             (unsigned) minor);
  } else if (major == ESP_BT_COD_MAJOR_DEV_PERIPHERAL || major == ESP_BT_COD_MAJOR_DEV_AV) {
    /* Heard, recognised, and passed over -- which without this line is
     * indistinguishable from not being heard at all.
     *
     * `audio:` and `hid:` both default to FALSE, and they are what
     * wants_speaker() and wants_input() return. So a panel built with one
     * of them on skips every device of the other kind IN SILENCE: the
     * device appears on the line above, nothing connects, and the scan
     * ends saying it heard something. That silence is the other half of
     * the mis-detection above -- with `hid:` off, a controller is skipped
     * whatever its class says, and the speaker beside it is taken. */
    const bool input_kind = major == ESP_BT_COD_MAJOR_DEV_PERIPHERAL || minor == 0x12;
    ESP_LOGW(TAG, "  that is %s, and this panel has `%s: true` off -- skipping it",
             input_kind ? "an input device (gamepad, keyboard, mouse, remote)" : "a speaker",
             input_kind ? "hid" : "audio");
  }
#else
  (void) addr;
  (void) cod;
  (void) name;
#endif
}

void PortallBT::pair() {
#ifdef CONFIG_BT_BLUEDROID_ENABLED
#ifdef USE_PORTALL_CARPLAY_WIRE
  if (this->accessory_discovery_) {
    ESP_LOGW(TAG, "Close the CarPlay laboratory discovery before pairing a speaker or controller");
    return;
  }
#endif
  if (!this->profiles_up_) {
    ESP_LOGW(TAG, "nothing to pair with yet -- no dongle has answered");
    return;
  }
  /* Refused rather than run, because a scan that pairs something and then
   * hangs it straight back up is worse than no scan: it costs the Wi-Fi for
   * ten seconds and leaves a bond nobody asked for. */
  if (this->bt_off_) {
    ESP_LOGW(TAG, "Bluetooth is switched off on this panel -- turn it on before pairing");
    return;
  }
  /* AN INQUIRY CANNOT FIND A DEVICE THAT IS ALREADY TALKING TO THIS PANEL,
   * and that is what "I can't pair any more" turns out to be.
   *
   * The first pairing works because nothing is remembered and nothing is
   * connected. Afterwards this component reconnects BY ADDRESS on a 2 s -> 60 s
   * clock, for ever, which is the whole design -- so by the time somebody
   * presses Pair again the speaker is connected to us, is therefore not
   * answering anybody's inquiry, and the scan hears silence. Reported from a
   * panel whose boot inquiry had heard that same speaker at -45 dBm six
   * seconds earlier, which is what rules out the radio and the distance.
   *
   * So pairing stops PAGING for the length of the scan -- an inquiry and a
   * page compete for one radio, and this component has already had a panel
   * page without pause while somebody tried to pair.
   *
   * WHAT IT NO LONGER DOES IS HANG EVERYTHING UP. It used to, and that was
   * the wrong half of the answer: a device that is connected to this panel is
   * one this panel already HAS, and heard_device now passes those over rather
   * than re-pairing them -- so there is nothing to be gained by dropping
   * them, and a great deal to lose. Reported as "pour faire un appareillage
   * c'est contraignant": pressing Pair stopped the music, dropped the
   * gamepad, and then paired the speaker that was already working. Replacing
   * a device that is already here is what Forget is for, and forget() still
   * hangs up first -- which is the case that fix was really written for. */
  /* ONE SCAN AT A TIME. A second press while the first is still running used
   * to reach esp_bt_gap_start_discovery, be refused, and be told to restart
   * the panel -- which is advice for a stack that is stuck, given to one that
   * is merely busy. */
  if (this->scan_deadline_ms_ != 0) {
    const int32_t left = (int32_t) (this->scan_deadline_ms_ - now_ms_());
    ESP_LOGW(TAG, "a scan is already running; it ends by itself within %u seconds",
             (unsigned) (left > 0 ? left / 1000 + 1 : 1));
    return;
  }
  this->reconnect_paused_ = true;
  this->reconnect_backoff_ms_ = 0;
  this->heard_ = 0;
  this->skipped_known_ = 0;
  this->pair_took_ = false;
  memset(this->pair_target_, 0, 6);
  this->note_links_for_scan_();

  // Discoverable only while this runs, so the panel is not in every phone's
  // Bluetooth list for the rest of its life for the sake of one pairing.
  const esp_err_t mode = esp_bt_gap_set_scan_mode(ESP_BT_CONNECTABLE, ESP_BT_GENERAL_DISCOVERABLE);
  if (mode != ESP_OK)
    ESP_LOGW(TAG, "could not make this panel discoverable (%d); a device that needs to see it "
                  "will not", (int) mode);

  // Same conversion as the probe's own inquiry, and for the same reason: the
  // specification counts this in units of 1.28 seconds.
  uint8_t length = (uint8_t) ((this->pair_seconds_ * 100 + 127) / 128);
  if (length < 1)
    length = 1;
  if (length > 0x30)
    length = 0x30;

  ESP_LOGI(TAG, "scanning for about %u seconds -- put the device in pairing mode now",
           (unsigned) ((length * 128) / 100));
  ESP_LOGW(TAG, "  the Wi-Fi will drop while this runs. An inquiry sweeps the whole 2.4 GHz");
  ESP_LOGW(TAG, "  band, and the picture on this panel comes over that band. It comes back");
  ESP_LOGW(TAG, "  the moment the scan ends, and nothing after this ever scans again.");
  /* CHECKED, because the silent version of this is the fault this repository
   * records more often than any other -- and here it wore the worst costume of
   * all: the three encouraging lines above print, discovery never starts, and
   * the log then says NOTHING. Not even "scan finished", because that line
   * comes from an event the stack only sends if it began. From the outside a
   * refused scan and a scan that heard nothing are the same silence. */
  /* Armed BEFORE the scan is asked for, not after: the stack's STOPPED event
   * comes from its own task and may arrive before this function returns, and
   * scan_stopped() ignores a STOPPED when no scan is armed. Armed after, that
   * STOPPED was thrown away and the panel waited out the whole deadline. */
  this->scan_deadline_ms_ = now_ms_() + (uint32_t) length * 1280 + SCAN_GRACE_MS;
  if (this->scan_deadline_ms_ == 0)
    this->scan_deadline_ms_ = 1;
  const esp_err_t started = esp_bt_gap_start_discovery(ESP_BT_INQ_MODE_GENERAL_INQUIRY, length, 0);
  if (started != ESP_OK) {
    this->scan_deadline_ms_ = 0;
    ESP_LOGE(TAG, "the scan did not start (%d) -- nothing is being looked for. Press this again "
                  "in a few seconds; if it keeps refusing, restart the panel.", (int) started);
    esp_bt_gap_set_scan_mode(ESP_BT_CONNECTABLE, ESP_BT_NON_DISCOVERABLE);
    this->resume_reconnect();
    return;
  }
  /* AND THE PANEL, NOT THE STACK, DECIDES WHEN IT IS OVER. The only thing that
   * ended a scan was Bluedroid's DISCOVERY_STOPPED event; if it never came,
   * nothing did. Reconnection stayed paused for the life of the firmware -- so
   * no remembered speaker or gamepad ever came back -- the panel stayed in
   * every phone's list, and the next press was refused with "restart the
   * panel". From the sofa that is exactly "I have to pull the dongle out or
   * restart the ESP", reported after a pairing whose log stopped at the lines
   * above.
   *
   * The inquiry itself is `length` units of 1.28 s by specification; after it
   * Bluedroid asks each device heard for its name, each of which can run to a
   * page timeout. SCAN_GRACE_MS covers that with room, and a scan cut short
   * there has already reported everything it heard: heard_device() runs on
   * each result as it arrives. The deadline itself is armed above, before the
   * scan is asked for. */
#endif
}

void PortallBT::scan_stopped() {
#ifdef CONFIG_BT_BLUEDROID_ENABLED
  /* Only a scan pair() started and the deadline has not already ended. The
     cancel the deadline sends produces a STOPPED of its own, later, and a
     second "scan finished" after the panel has said it gave up would read as
     a scan that ran twice. */
  if (this->scan_deadline_ms_ == 0)
    return;
  this->scan_deadline_ms_ = 0;
  ESP_LOGI(TAG, "scan finished, %u device(s) heard; the Wi-Fi should come back now",
           (unsigned) this->heard_);
  // A count of zero used to read exactly like a scan that never started,
  // and the two need different next steps: nothing heard is a device not
  // in pairing mode, or one still connected somewhere else.
  if (this->heard_ == 0)
    ESP_LOGW(TAG, "  nothing answered. Put the device in PAIRING mode -- a speaker already "
                  "connected to a telephone or a car will not answer a scan.");
  this->end_scan_();
#endif
}

void PortallBT::scan_deadline_tick_() {
#ifdef CONFIG_BT_BLUEDROID_ENABLED
  if (this->scan_deadline_ms_ == 0)
    return;
  if ((int32_t) (now_ms_() - this->scan_deadline_ms_) < 0)
    return;
  this->scan_deadline_ms_ = 0;
  // Said at error level because it is the evidence: the stack never said the
  // scan ended, and which half of the transport lost that is the next question.
  ESP_LOGE(TAG, "the scan never reported that it ended, so this panel is ending it: "
                "%u device(s) heard, reconnection resumed, no longer discoverable",
           (unsigned) this->heard_);
  esp_bt_gap_cancel_discovery();
  this->end_scan_();
#endif
}

void PortallBT::end_scan_() {
#ifdef CONFIG_BT_BLUEDROID_ENABLED
  /* Back to CONNECTABLE and NOT discoverable, which is what setup() chose and
     pair() says it only lifts for the length of a scan. Nothing ever put it
     back: after the first pairing a panel stayed in every phone's Bluetooth
     list until it was restarted. A device being paired needs none of it -- this
     panel pages that device, not the other way round. */
  esp_bt_gap_set_scan_mode(ESP_BT_CONNECTABLE, ESP_BT_NON_DISCOVERABLE);
  this->connect_pair_target_();
  this->resume_reconnect();
  this->say_pairing_later();
#endif
}

void PortallBT::connect_pair_target_() {
#ifdef CONFIG_BT_BLUEDROID_ENABLED
  /* THE CONNECTION IS ASKED FOR ONLY ONCE THE SCAN HAS STOPPED, which is the
   * order Espressif's own A2DP source example keeps: heard -> cancel ->
   * DISCOVERY_STOPPED -> connect (examples/bluetooth/bluedroid/classic_bt/
   * a2dp_source, v5.5.5). This component asked for it in the same breath as
   * the cancel, while the stack was still in its search -- an inquiry being
   * cancelled, a page started beside it -- and reported as "il me dit
   * d'attendre 10 s mais rien ne fait", pairing that worked once after a
   * restart and not again until the next one. */
  if (!this->pair_took_ || !addr_set(this->pair_target_))
    return;
  esp_bd_addr_t target;
  memcpy(target, this->pair_target_, 6);
  if (this->pair_as_speaker_) {
#ifdef CONFIG_BT_A2DP_ENABLE
    /* THIS ONE REPLACES, so it is the one place a pairing still hangs
     * something up -- and the only one.
     *
     * A panel drives ONE speaker: A2DP source is a single stream with one
     * encoder, and `Remembered` has one slot for it. So a speaker taken here
     * is not being added beside the old one, it is taking its place, and
     * leaving the old link up would have the stack asked for a second sink it
     * cannot carry. Input devices have four slots and are genuinely added, so
     * nothing is dropped for them. */
    /* Not connected here: WANTED, and sink_step_() hangs the old one up and
     * connects this one once the stack is free -- see request_sink_() for
     * why doing both in the same breath was a request the stack threw away. */
    this->request_sink_(target);
#endif
  } else {
#ifdef CONFIG_BT_HID_HOST_ENABLED
    esp_bt_hid_host_connect(target);
#endif
  }
#endif
}

void PortallBT::drop_link_to_(const uint8_t *addr, bool speaker) {
#ifdef CONFIG_BT_BLUEDROID_ENABLED
  if (!addr_set(addr))
    return;
  esp_bd_addr_t target;
  memcpy(target, addr, 6);
  if (speaker) {
#ifdef CONFIG_BT_A2DP_ENABLE
    esp_a2d_source_disconnect(target);
#endif
  } else {
#ifdef CONFIG_BT_HID_HOST_ENABLED
    esp_bt_hid_host_disconnect(target);
#endif
  }
#else
  (void) addr;
  (void) speaker;
#endif
}

void PortallBT::drop_links_() {
#if defined(CONFIG_BT_A2DP_ENABLE)
  char text[18];
  if (this->a2dp_open_ && addr_set(this->open_sink_)) {
    say_addr(text, this->open_sink_);
    ESP_LOGI(TAG, "  hanging up the speaker %s first -- a connected device answers no inquiry",
             text);
    esp_a2d_source_disconnect(this->open_sink_);
  }
#endif
#if defined(CONFIG_BT_HID_HOST_ENABLED)
  char hid_text[18];
  for (uint8_t i = 0; i < MAX_INPUTS; i++) {
    InputDevice &d = this->inputs_[i];
    if (!d.used || !addr_set(d.addr))
      continue;
    say_addr(hid_text, d.addr);
    ESP_LOGI(TAG, "  hanging up the input device %s first", hid_text);
    this->drop_link_to_(d.addr, false);
  }
#endif
}

void PortallBT::note_links_for_scan_() {
  this->pair_links_[0] = '\0';
  this->pair_link_count_ = 0;
#ifdef CONFIG_BT_BLUEDROID_ENABLED
  // The NAME where there is one, for the same reason describe_role prefers it:
  // "UGREEN-90748" is what somebody recognises, and the address is what a
  // Forget button acts on.
  auto append = [this](const uint8_t *addr, const char *name) {
    char text[18];
    say_addr(text, addr);
    const size_t used = strlen(this->pair_links_);
    const size_t room = sizeof(this->pair_links_) - used;
    if (room <= 4) {
      this->pair_link_count_++;
      return;
    }
    snprintf(this->pair_links_ + used, room, "%s%s%s%s%s", used != 0 ? ", " : "",
             name[0] != '\0' ? name : "", name[0] != '\0' ? " (" : "", text,
             name[0] != '\0' ? ")" : "");
    this->pair_link_count_++;
  };
#ifdef CONFIG_BT_A2DP_ENABLE
  if (this->a2dp_open_ && addr_set(this->open_sink_))
    append(this->open_sink_, this->sink_name_);
#endif
  for (uint8_t i = 0; i < MAX_INPUTS; i++) {
    if (this->inputs_[i].open)
      append(this->inputs_[i].addr, this->inputs_[i].name);
  }
#endif
}

void PortallBT::say_pairing_later() {
  // Defined here rather than inline in the header, and the reason is narrower
  // than it first looked: now_ms_() is a free `static` function in THIS file,
  // not a member, so the header cannot see it at all -- a member declared
  // later would have been fine. Written inline first, and checkbt.py named the
  // line in one pass across five configurations.
  this->pair_report_due_ms_ = now_ms_() + 3000;
}

bool PortallBT::is_open_(const uint8_t *addr) const {
#ifdef CONFIG_BT_BLUEDROID_ENABLED
#ifdef CONFIG_BT_A2DP_ENABLE
  if (this->a2dp_open_ && memcmp(this->open_sink_, addr, 6) == 0)
    return true;
#endif
  const int8_t slot = this->slot_for_addr_(addr);
  return slot >= 0 && this->inputs_[slot].open;
#else
  (void) addr;
  return false;
#endif
}

void PortallBT::pair_report_tick_() {
#ifdef CONFIG_BT_BLUEDROID_ENABLED
  if (this->pair_report_due_ms_ == 0)
    return;
  if ((int32_t) (now_ms_() - this->pair_report_due_ms_) < 0)
    return;
  this->pair_report_due_ms_ = 0;

  char text[18];
  if (this->pair_took_ && this->is_open_(this->pair_target_)) {
    say_addr(text, this->pair_target_);
    ESP_LOGI(TAG, "pairing finished: %s is connected. Nothing will scan again -- from now on "
                  "this panel reconnects by address.", text);
  } else if (this->pair_took_) {
    /* It found something and the connection did not come up. Said apart from
       the two below, because the next step is different: the device answered
       the scan, so it is there and awake -- what failed is the pairing. */
    say_addr(text, this->pair_target_);
    ESP_LOGW(TAG, "pairing finished: %s answered the scan but has not connected. Put it back "
                  "in pairing mode and press the button again.", text);
  } else if (this->heard_ == 0) {
    ESP_LOGW(TAG, "pairing finished and nothing answered the scan. Put the device in PAIRING "
                  "mode and press the button again; a speaker already connected to a telephone "
                  "or a car does not answer.");
    /* AND SAY WHAT THIS PANEL ITSELF WAS DOING AT THE TIME, because that is
       the other half and the log could not say it. Nothing heard has two
       causes with different next steps -- the device was not discoverable, or
       this panel's radio was busy -- and only the second is ours. An inquiry
       and an established link share one controller. Two runs of this line,
       one with something connected and one without, settle it. */
    if (this->pair_link_count_ != 0)
      ESP_LOGW(TAG, "  this panel was connected to %u device(s) while it scanned: %s. An inquiry "
                    "and a live link share one radio -- if this keeps happening, press Forget "
                    "first and scan with nothing connected.",
               (unsigned) this->pair_link_count_, this->pair_links_);
    else
      ESP_LOGW(TAG, "  and nothing was connected to this panel while it scanned, so the radio "
                    "was free -- the device itself did not answer.");
  } else if (this->skipped_known_ == this->heard_) {
    /* Everything it heard, it already had. Without this the line below says
       "none of them connected", which reads as a fault and sends somebody to
       look at the class of device -- when the panel was in fact doing exactly
       what it should and the next step is a different button entirely. */
    ESP_LOGI(TAG, "pairing finished: the %u device(s) heard are ones this panel already has, so "
                  "nothing was changed. Put the NEW device in pairing mode, or press a Forget "
                  "button to replace one of these.",
             (unsigned) this->heard_);
  } else {
    ESP_LOGW(TAG, "pairing finished: %u device(s) heard, none of them connected. Only a speaker "
                  "or an input device is taken, and only if this panel was asked for that kind.",
             (unsigned) this->heard_);
  }
#endif
}

void PortallBT::resume_reconnect() {
#ifdef CONFIG_BT_BLUEDROID_ENABLED
  if (!this->reconnect_paused_)
    return;
  this->reconnect_paused_ = false;
  // From the short end of the backoff: whatever was just paired should come
  // back at once, and a scan that found nothing should put a remembered device
  // back where it was.
  this->reconnect_backoff_ms_ = RECONNECT_FIRST_MS;
  this->reconnect_due_ms_ = now_ms_() + RECONNECT_FIRST_MS;
#endif
}

#ifdef USE_PORTALL_CARPLAY_WIRE
// The GAP callback remains owned by portall_bt. Mutex protects the comparison
// across the Bluedroid callback task and the ESPHome loop/API actions.
bool PortallBT::begin_accessory_pairing(bool keyboard) {
#ifdef CONFIG_BT_BLUEDROID_ENABLED
  std::lock_guard<std::mutex> guard(this->accessory_mutex_);
  if (!this->accessory_discovery_.load() || this->accessory_iocap_changed_ || this->accessory_forget_pending_) return false;
  esp_bt_io_cap_t cap = keyboard ? ESP_BT_IO_CAP_IN : ESP_BT_IO_CAP_IO;
  const auto err = esp_bt_gap_set_security_param(ESP_BT_SP_IOCAP_MODE, &cap, sizeof(cap));
  if (err != ESP_OK) {
    ESP_LOGW(TAG, "SSP IO capability rejected: %s", esp_err_to_name(err));
    return false;
  }
  this->accessory_iocap_changed_ = true;
  this->accessory_pairing_.begin(keyboard);
  ESP_LOGI(TAG, "CarPlay SSP %s requested", keyboard ? "KeyboardOnly" : "DisplayYesNo");
  return true;
#else
  return false;
#endif
}
bool PortallBT::end_accessory_pairing() {
#ifdef CONFIG_BT_BLUEDROID_ENABLED
  std::lock_guard<std::mutex> guard(this->accessory_mutex_);
  auto &p = this->accessory_pairing_;
  bool ok = true;
  if (p.state == AccessoryPairing::COMPARE)
    ok = esp_bt_gap_ssp_confirm_reply(p.peer, false) == ESP_OK;
  else if (p.state == AccessoryPairing::ENTER_PASSKEY)
    ok = esp_bt_gap_ssp_passkey_reply(p.peer, false, 0) == ESP_OK;
  p.end();
  if (this->accessory_iocap_changed_) {
    esp_bt_io_cap_t cap = ESP_BT_IO_CAP_NONE;
    if (esp_bt_gap_set_security_param(ESP_BT_SP_IOCAP_MODE, &cap, sizeof(cap)) != ESP_OK) {
      ESP_LOGE(TAG, "SSP mode restoration rejected; restart required");
      return false;
    }
    this->accessory_iocap_changed_ = false;
  }
  return ok;
#else
  return true;
#endif
}
bool PortallBT::accessory_ssp_request(uint8_t *peer, bool entry, uint32_t code) {
#ifdef CONFIG_BT_BLUEDROID_ENABLED
  std::lock_guard<std::mutex> guard(this->accessory_mutex_);
  if (!this->accessory_discovery_.load()) return false;
  auto &p = this->accessory_pairing_;
  if (entry ? p.request_entry(peer, now_ms_()) : p.request(peer, code, now_ms_())) {
    memcpy(this->accessory_last_peer_, peer, 6);
    ESP_LOGI(TAG, "CarPlay SSP %s pending (25 s), enter phone digits in Home Assistant",
             entry ? "passkey entry" : "numeric comparison");
  } else if (p.same_peer(peer) && (entry ? p.state == AccessoryPairing::ENTER_PASSKEY :
                                  (p.state == AccessoryPairing::COMPARE && p.code == code))) {
    // A duplicate must not restart the deadline.
  } else {
    if (entry) esp_bt_gap_ssp_passkey_reply(peer, false, 0);
    else esp_bt_gap_ssp_confirm_reply(peer, false);
    if (entry != p.keyboard() && p.can_request(peer)) p.state = AccessoryPairing::METHOD_MISMATCH;
    ESP_LOGW(TAG, "CarPlay SSP unexpected %s rejected", entry ? "passkey request" : "comparison");
  }
  return true;
#else
  return false;
#endif
}
bool PortallBT::accessory_reject_pin(uint8_t *peer) {
#ifdef CONFIG_BT_BLUEDROID_ENABLED
  std::lock_guard<std::mutex> guard(this->accessory_mutex_);
  if (!this->accessory_discovery_.load()) return false;
  esp_bt_pin_code_t pin{};
  esp_bt_gap_pin_reply(peer, false, 0, pin);
  ESP_LOGW(TAG, "CarPlay legacy PIN rejected");
  return true;
#else
  return false;
#endif
}
void PortallBT::accessory_auth_result(const uint8_t *peer, bool ok, int status) {
  std::lock_guard<std::mutex> guard(this->accessory_mutex_);
  if (!this->accessory_discovery_.load()) return;
  auto &p = this->accessory_pairing_;
  const auto before = p.state;
  const bool matched = p.auth(peer, ok);
  if (matched && ok) memcpy(this->accessory_last_peer_, peer, 6);
  ESP_LOGI(TAG, "CarPlay SSP auth callback: status=%d peer_matched=%s stage=%d->%d",
           status, matched ? "yes" : "no", static_cast<int>(before), static_cast<int>(p.state));
  if (matched && p.state == AccessoryPairing::AUTHENTICATED && before == AccessoryPairing::READY)
    ESP_LOGI(TAG, "CarPlay Bluetooth authentication observed; no numeric approval claimed");
}
void PortallBT::accessory_pairing_tick() {
#ifdef CONFIG_BT_BLUEDROID_ENABLED
  std::lock_guard<std::mutex> guard(this->accessory_mutex_);
  auto &p = this->accessory_pairing_;
  if (p.expired(now_ms_())) {
    if (p.state == AccessoryPairing::ENTER_PASSKEY) {
      esp_bt_gap_ssp_passkey_reply(p.peer, false, 0);
      p.state = AccessoryPairing::ENTRY_EXPIRED;
      ESP_LOGW(TAG, "CarPlay SSP passkey entry expired");
    } else {
      esp_bt_gap_ssp_confirm_reply(p.peer, false);
      p.state = AccessoryPairing::FAILED;
      ESP_LOGW(TAG, "CarPlay SSP comparison expired");
    }
  }
#endif
}
void PortallBT::confirm_accessory_code(const std::string &code) {
#ifdef CONFIG_BT_BLUEDROID_ENABLED
  std::lock_guard<std::mutex> guard(this->accessory_mutex_);
  auto &p = this->accessory_pairing_;
  if (!this->accessory_discovery_.load()) return;
  if (p.state == AccessoryPairing::ENTER_PASSKEY) {
    uint32_t value = 0;
    if (!p.parse_entry(code, now_ms_(), value)) {
      ESP_LOGW(TAG, "CarPlay SSP passkey must be six digits within the live window");
      return;
    }
    const auto err = esp_bt_gap_ssp_passkey_reply(p.peer, true, value);
    p.state = err == ESP_OK ? AccessoryPairing::PASSKEY_SENT : AccessoryPairing::FAILED;
    ESP_LOGI(TAG, "CarPlay SSP passkey submission: %s", esp_err_to_name(err));
    return;
  }
  if (!p.accepts(code, now_ms_())) {
    ESP_LOGW(TAG, "CarPlay SSP confirmation refused: no matching live comparison");
    return;
  }
  const auto err = esp_bt_gap_ssp_confirm_reply(p.peer, true);
  p.state = err == ESP_OK ? AccessoryPairing::CONFIRMED : AccessoryPairing::FAILED;
  ESP_LOGI(TAG, "CarPlay SSP confirmation request: %s", esp_err_to_name(err));
#endif
}
std::string PortallBT::accessory_code() {
  std::lock_guard<std::mutex> guard(this->accessory_mutex_);
  return this->accessory_pairing_.expired(now_ms_()) ? "" : this->accessory_pairing_.digits();
}
AccessoryPairing::State PortallBT::accessory_pairing_state() {
  std::lock_guard<std::mutex> guard(this->accessory_mutex_);
  return this->accessory_pairing_.state;
}

bool PortallBT::accessory_accept_rfcomm(const uint8_t *peer) {
  std::lock_guard<std::mutex> guard(this->accessory_mutex_);
  if (!this->accessory_discovery_.load()) return false;
  auto &p = this->accessory_pairing_;
  if (!p.allows_rfcomm(peer)) {
    if (p.keyboard() && p.can_request(peer)) p.state = AccessoryPairing::NO_ENTRY;
    return false;
  }
  memcpy(this->accessory_last_peer_, peer, 6);
  return true;
}
void PortallBT::forget_accessory_peer() {
#ifdef CONFIG_BT_BLUEDROID_ENABLED
  std::lock_guard<std::mutex> guard(this->accessory_mutex_);
  auto *peer = this->accessory_last_peer_;
  if (!this->profiles_up_ || this->bt_off_ || this->accessory_discovery_.load() ||
      this->reconnect_paused_ || this->accessory_forget_pending_ || !addr_set(peer)) {
    ESP_LOGW(TAG, "CarPlay forget refused: stop the test, wait for cleanup, and observe a peer this boot");
    return;
  }
  bool protected_role = this->remembered_input_(peer) || this->is_open_(peer);
#ifdef CONFIG_BT_A2DP_ENABLE
  protected_role |= (this->remembered_.has_sink && memcmp(peer, this->remembered_.sink, 6) == 0) ||
                    this->sink_slot_(peer) >= 0;
#endif
  if (protected_role) {
    ESP_LOGW(TAG, "CarPlay forget refused: peer is also an ordinary Bluetooth audio/input device");
    return;
  }
  const auto err = esp_bt_gap_remove_bond_device(peer);
  this->accessory_forget_pending_ = err == ESP_OK;
  ESP_LOGI(TAG, "CarPlay last peer bond removal requested: %s", esp_err_to_name(err));
#endif
}
void PortallBT::accessory_forget_result(const uint8_t *peer, bool ok, int status) {
  std::lock_guard<std::mutex> guard(this->accessory_mutex_);
  if (!this->accessory_forget_pending_ || memcmp(peer, this->accessory_last_peer_, 6) != 0) return;
  this->accessory_forget_pending_ = false;
  if (ok) memset(this->accessory_last_peer_, 0, 6);
  ESP_LOGI(TAG, "CarPlay last peer bond removal completed: status=%d", status);
}
#endif

void PortallBT::set_bt_enabled(bool on) {
  if (this->bt_off_ != !on)
    return;  // already where it is being asked to go
  this->bt_off_ = !on;
  if (!on) {
    ESP_LOGI(TAG, "Bluetooth off: hanging up and no longer paging for paired devices");
    this->drop_links_();
#ifdef CONFIG_BT_BLUEDROID_ENABLED
    this->reconnect_backoff_ms_ = 0;
#endif
    return;
  }
  ESP_LOGI(TAG, "Bluetooth on: looking for the remembered device(s) again");
#ifdef CONFIG_BT_BLUEDROID_ENABLED
  // From the short end, so a speaker in the room comes back at once rather
  // than after whatever the backoff had grown to before it was switched off.
  this->reconnect_backoff_ms_ = RECONNECT_FIRST_MS;
  this->reconnect_due_ms_ = now_ms_() + RECONNECT_FIRST_MS;
#endif
}

// A controller that has just come back: everything remembered is asked for at
// once, rather than at the end of whatever the backoff grew to while nothing
// could answer. Bluetooth switched off stays off, and a pairing scan keeps the
// radio to itself until it ends.
void PortallBT::reconnect_soon_() {
#ifdef CONFIG_BT_BLUEDROID_ENABLED
  if (this->bt_off_ || this->reconnect_paused_)
    return;
  this->reconnect_backoff_ms_ = RECONNECT_FIRST_MS;
  this->reconnect_due_ms_ = now_ms_();
#endif
}

void PortallBT::note_remote_name(const uint8_t *addr, const char *name) {
#ifdef CONFIG_BT_BLUEDROID_ENABLED
  if (addr == nullptr || name == nullptr)
    return;
  // Which places this belongs in is decided by the ADDRESS, not by which
  // event carried it: a pairing and a name request can both arrive for either
  // role, and a device this panel does not remember has nowhere to go.
  //
  // EVERY place the address is, not the first one found. The speaker playing
  // is in two: `sink_name_`, which its own entity reads, and its row in the
  // list of remembered speakers. Writing only the first left that row nameless
  // the moment another speaker was chosen -- a list on a screen with one bare
  // address in it, the one that had just been playing.
  char *places[3] = {nullptr, nullptr, nullptr};
  uint8_t count = 0;
  const int8_t input = this->slot_for_addr_(addr);
  if (input >= 0)
    places[count++] = this->inputs_[input].name;
  if (this->remembered_.has_sink && memcmp(addr, this->remembered_.sink, 6) == 0)
    places[count++] = this->sink_name_;
  const int8_t sink = this->sink_slot_(addr);
  if (sink >= 0)
    places[count++] = this->sink_names_[sink];
  if (count == 0)
    return;

  // The printable run, and no further. A device does not have to terminate a
  // fixed-width field -- a TP-Link dongle padded its own with something else
  // and printed "TP-Link UB5A Adapter????????????????" on a panel, which this
  // component has already been caught by once.
  size_t take = 0;
  while (take < MAX_REMOTE_NAME && name[take] != '\0') {
    const unsigned char c = (unsigned char) name[take];
    if (c < 0x20 || c > 0x7E)
      break;
    take++;
  }
  for (uint8_t i = 0; i < count; i++) {
    memcpy(places[i], name, take);
    places[i][take] = '\0';
  }
#else
  (void) addr;
  (void) name;
#endif
}

void PortallBT::ask_remote_name_(const uint8_t *addr) {
#ifdef CONFIG_BT_BLUEDROID_ENABLED
  if (addr == nullptr)
    return;
  // Over a link that is already open, so this pages nobody and sweeps nothing.
  // The answer comes back as ESP_BT_GAP_READ_REMOTE_NAME_EVT, or not at all --
  // which costs the name and never the connection.
  esp_bt_gap_read_remote_name((uint8_t *) addr);
#else
  (void) addr;
#endif
}

std::string PortallBT::describe_device_(const uint8_t *addr, const char *name, bool open,
                                        int8_t battery) const {
#ifdef CONFIG_BT_BLUEDROID_ENABLED
  char text[18];
  say_addr(text, addr);
  std::string out = name[0] != '\0' ? std::string(name) + " (" + text + ")" : std::string(text);
  if (this->bt_off_)
    return out + " (Bluetooth off)";
  if (!open)
    return out + " paired, away";
  // Its battery, where the device reports one -- a controller left on the
  // sofa says it is nearly flat before it stops answering.
  if (battery >= 0)
    return out + " connected, battery " + std::to_string((int) battery) + "%";
  return out + " connected";
#else
  (void) addr;
  (void) name;
  (void) open;
  (void) battery;
  return "none";
#endif
}

std::string PortallBT::describe_input(uint8_t slot) const {
#ifdef CONFIG_BT_BLUEDROID_ENABLED
  if (slot >= MAX_INPUTS || !this->inputs_[slot].used)
    return "none";
  const InputDevice &d = this->inputs_[slot];
  return this->describe_device_(d.addr, d.name, d.open, d.battery);
#else
  (void) slot;
  return "none";
#endif
}

std::string PortallBT::describe_role(bool speaker) const {
#ifdef CONFIG_BT_BLUEDROID_ENABLED
  // The NAME first when there is one, because that is what somebody reading a
  // card is looking for -- "Orange TV remote" rather than A4:C1:38:9E:22:07.
  // The address stays beside it: two remotes of the same model are the same
  // name, and it is the address that a pair or forget action works on.
  auto one_device = [this](const uint8_t *addr, const char *name, bool open, int8_t battery = -1) {
    return this->describe_device_(addr, name, open, battery);
  };

  if (speaker) {
    if (!this->remembered_.has_sink)
      return "none";
    return one_device(this->remembered_.sink, this->sink_name_, this->a2dp_open_);
  }

  /* A LIST, because there are up to four of them now. Bounded at 200
     characters rather than run to whatever it comes to: a text sensor's state
     has a limit, and a line cut off mid-address reads as a fault in the
     panel. What was left out says so instead. */
  std::string out;
  uint8_t shown = 0, total = 0;
  for (uint8_t i = 0; i < MAX_INPUTS; i++) {
    const InputDevice &d = this->inputs_[i];
    if (!d.used || !d.remembered)
      continue;
    total++;
    const std::string entry = one_device(d.addr, d.name, d.open, d.battery);
    if (out.size() + entry.size() + 2 > 200)
      continue;
    if (!out.empty())
      out += ", ";
    out += entry;
    shown++;
  }
  if (total == 0)
    return "none";
  if (shown < total)
    out += ", +" + std::to_string(total - shown) + " more";
  return out;
#else
  (void) speaker;
  return "none";
#endif
}

void PortallBT::forget_one(bool speaker) {
#ifdef CONFIG_BT_BLUEDROID_ENABLED
  if (!this->profiles_up_) {
    ESP_LOGW(TAG, "nothing to forget yet -- no dongle has answered");
    return;
  }
  char text[18];

  if (speaker) {
    /* A SPEAKER THAT IS CONNECTED BUT NOT REMEMBERED IS STILL SOMETHING TO
     * FORGET, and saying "nothing to forget" at it is the fault that was
     * reported.
     *
     * From a household's side this button means "get rid of that thing", and
     * the stored record is only half of what that is. The two can disagree --
     * a blanket forget clears the record and the disconnection lands a moment
     * later, a device connects that this panel has no room to remember -- and
     * every one of those states used to print "no speaker is remembered" and
     * do nothing at all while the speaker went on playing. */
    const bool connected = this->a2dp_open_ && addr_set(this->open_sink_);
    if (!this->remembered_.has_sink && !connected) {
      ESP_LOGW(TAG, "no speaker is remembered and none is connected, so there is nothing to "
                    "forget");
      return;
    }

    /* Hang up FIRST, for the reason forget() records: removing a bond under a
     * live ACL leaves the device connected with its key gone, so the next scan
     * cannot see it AND it can no longer come back on its own. Both addresses,
     * because they need not be the same one. */
    if (connected) {
      say_addr(text, this->open_sink_);
      ESP_LOGI(TAG, "hanging up the speaker %s", text);
      this->drop_link_to_(this->open_sink_, true);
    }
    if (this->remembered_.has_sink) {
      say_addr(text, this->remembered_.sink);
      this->drop_link_to_(this->remembered_.sink, true);
      esp_bd_addr_t target;
      memcpy(target, this->remembered_.sink, 6);
      esp_bt_gap_remove_bond_device(target);
      ESP_LOGI(TAG, "forgot the speaker %s -- link key and role both", text);
      const int8_t listed = this->sink_slot_(this->remembered_.sink);
      if (listed >= 0)
        this->drop_sink_((uint8_t) listed);
    }
    memset(this->sink_want_, 0, 6);

    /* CLEARED HERE rather than left to the disconnection event, and the input
     * side has always done so. Waiting means this panel goes on believing it
     * has a speaker -- so sound keeps being pushed into a ring for a device
     * that has been forgotten, and a second press of this button answers
     * "nothing to forget" about a link that is still up. */
    this->remembered_.has_sink = false;
    memset(this->remembered_.sink, 0, 6);
    this->sink_name_[0] = '\0';
    this->a2dp_open_ = false;
    memset(this->open_sink_, 0, 6);
    this->remembered_pref_.save(&this->remembered_);
    return;
  }

  /* EVERY INPUT DEVICE. This is the way back from a gamepad somebody gave
     away and the way to make room when all four slots are taken; one device
     at a time is forget_input(slot), for a screen that lists the slots. */
  uint8_t gone = 0;
  for (uint8_t i = 0; i < MAX_INPUTS; i++) {
    if (this->forget_input_slot_(i))
      gone++;
  }
  if (gone == 0) {
    ESP_LOGW(TAG, "no input device is remembered and none is connected, so there is nothing to "
                  "forget");
    return;
  }
  this->save_inputs_();
#else
  (void) speaker;
#endif
}

void PortallBT::forget_input(uint8_t slot) {
#ifdef CONFIG_BT_BLUEDROID_ENABLED
  if (!this->profiles_up_) {
    ESP_LOGW(TAG, "nothing to forget yet -- no dongle has answered");
    return;
  }
  if (slot >= MAX_INPUTS) {
    ESP_LOGW(TAG, "there is no input slot %u -- they run from 1 to %u", (unsigned) slot + 1,
             (unsigned) MAX_INPUTS);
    return;
  }
  if (!this->forget_input_slot_(slot)) {
    ESP_LOGW(TAG, "input slot %u is empty, so there is nothing to forget", (unsigned) slot + 1);
    return;
  }
  this->save_inputs_();
#else
  (void) slot;
#endif
}

bool PortallBT::forget_input_slot_(uint8_t i) {
#ifdef CONFIG_BT_BLUEDROID_ENABLED
  char text[18];
  {
    InputDevice &d = this->inputs_[i];
    /* `used` rather than `used && remembered`: a device that connected when
       every slot was full holds a slot without being remembered, and it is
       exactly as much "get rid of that thing" as the rest. It used to be
       skipped here and by drop_links_ alike, so no button in this component
       could hang it up. */
    if (!d.used)
      return false;
    say_addr(text, d.addr);
    esp_bd_addr_t target;
    memcpy(target, d.addr, 6);
    this->drop_link_to_(d.addr, false);
    if (d.remembered)
      esp_bt_gap_remove_bond_device(target);
    ESP_LOGI(TAG, "forgot the input device %s -- %s", text,
             d.remembered ? "link key and role both" : "it was connected without being remembered");
    /* The map is NOT freed with it. A slot that has held a device keeps its
       9 KiB for the next one, because releasing and retaking a block that
       size on a board's heap is how it gets fragmented. */
    HidReportMap *keep = d.map;
    d = InputDevice{};
    d.map = keep;
    if (d.map != nullptr)
      d.map->clear();
  }
  return true;
#else
  (void) i;
  return false;
#endif
}

void PortallBT::forget() {
#ifdef CONFIG_BT_BLUEDROID_ENABLED
  if (!this->profiles_up_) {
    ESP_LOGW(TAG, "nothing to forget yet -- no dongle has answered");
    return;
  }
  /* Hang up FIRST. Removing a bond while the ACL is still up leaves a live
   * connection whose key the stack has just deleted -- and the device stays
   * connected, so the pairing run that follows scans for something that cannot
   * answer. That is the reported "even Forget does not help". */
  this->drop_links_();

  const int bonded = esp_bt_gap_get_bond_device_num();
  if (bonded > 0) {
    esp_bd_addr_t list[8];
    int count = bonded < 8 ? bonded : 8;
    if (esp_bt_gap_get_bond_device_list(&count, list) == ESP_OK) {
      for (int i = 0; i < count; i++)
        esp_bt_gap_remove_bond_device(list[i]);
    }
  }
  // Every store, or the next start would ask an address Bluedroid no longer
  // has a key for, for ever, on a backoff.
  this->remembered_ = Remembered{};
  this->remembered_pref_.save(&this->remembered_);
  this->remembered_inputs_ = RememberedInputs{};
  this->inputs_pref_.save(&this->remembered_inputs_);
  this->remembered_sinks_ = RememberedSinks{};
  this->sinks_pref_.save(&this->remembered_sinks_);
  memset(this->sink_names_, 0, sizeof(this->sink_names_));
  memset(this->sink_want_, 0, 6);
  // The names go with them. A name left beside an address that has changed
  // reads as correct, which is worse than showing no name at all.
  this->sink_name_[0] = '\0';
  // And the live state, for the reason forget_one records: leaving it to the
  // disconnection event means this panel believes it still has a speaker in
  // between, and the next press of a Forget button answers about a record
  // rather than about the link that is still up.
  this->a2dp_open_ = false;
  memset(this->open_sink_, 0, 6);
  for (uint8_t i = 0; i < MAX_INPUTS; i++) {
    HidReportMap *keep = this->inputs_[i].map;
    this->inputs_[i] = InputDevice{};
    this->inputs_[i].map = keep;
    if (keep != nullptr)
      keep->clear();
  }
  ESP_LOGI(TAG, "forgot %d paired device(s), link keys and roles both", bonded);
#endif
}

int8_t PortallBT::sink_slot_(const uint8_t *addr) const {
  for (uint8_t i = 0; i < this->remembered_sinks_.count && i < MAX_SINKS; i++)
    if (memcmp(this->remembered_sinks_.addr[i], addr, 6) == 0)
      return (int8_t) i;
  return -1;
}

void PortallBT::add_sink_(const uint8_t *addr) {
  if (this->sink_slot_(addr) >= 0)
    return;
  uint8_t at = this->remembered_sinks_.count;
  if (at >= MAX_SINKS) {
    /* FULL. The newest speaker is the one somebody just paired, so it stays;
       the LAST row that is not the one playing makes room, and says so. */
    at = MAX_SINKS - 1;
    if (this->remembered_.has_sink && memcmp(this->remembered_sinks_.addr[at], this->remembered_.sink, 6) == 0)
      at = MAX_SINKS - 2;
    char text[18];
    say_addr(text, this->remembered_sinks_.addr[at]);
    ESP_LOGW(TAG, "%u speakers are remembered already; %s makes room for the new one", (unsigned) MAX_SINKS,
             text);
  } else {
    this->remembered_sinks_.count++;
  }
  memcpy(this->remembered_sinks_.addr[at], addr, 6);
  this->sink_names_[at][0] = '\0';
  this->sinks_pref_.save(&this->remembered_sinks_);
}

void PortallBT::drop_sink_(uint8_t slot) {
  if (slot >= this->remembered_sinks_.count)
    return;
  for (uint8_t i = slot; i + 1 < this->remembered_sinks_.count; i++) {
    memcpy(this->remembered_sinks_.addr[i], this->remembered_sinks_.addr[i + 1], 6);
    memcpy(this->sink_names_[i], this->sink_names_[i + 1], sizeof(this->sink_names_[i]));
  }
  this->remembered_sinks_.count--;
  memset(this->remembered_sinks_.addr[this->remembered_sinks_.count], 0, 6);
  this->sink_names_[this->remembered_sinks_.count][0] = '\0';
  this->sinks_pref_.save(&this->remembered_sinks_);
}

void PortallBT::use_speaker(uint8_t slot) {
#if defined(CONFIG_BT_BLUEDROID_ENABLED) && defined(CONFIG_BT_A2DP_ENABLE)
  if (slot >= this->remembered_sinks_.count) {
    ESP_LOGW(TAG, "no speaker is remembered in slot %u", (unsigned) slot + 1);
    return;
  }
  const uint8_t *addr = this->remembered_sinks_.addr[slot];
  char text[18];
  say_addr(text, addr);
  if (this->a2dp_open_ && memcmp(this->open_sink_, addr, 6) == 0) {
    ESP_LOGI(TAG, "%s is already the speaker playing", text);
    return;
  }
  ESP_LOGI(TAG, "switching to the speaker %s", text);
  /* IT BECOMES THE SPEAKER NOW, not once it has connected: the reconnection
     clock pages the speaker in `Remembered`, and leaving the old one there
     would have it paged back the moment it was hung up. */
  memcpy(this->remembered_.sink, addr, 6);
  this->remembered_.has_sink = true;
  this->remembered_pref_.save(&this->remembered_);
  memcpy(this->sink_name_, this->sink_names_[slot], sizeof(this->sink_name_));
  this->reconnect_backoff_ms_ = RECONNECT_FIRST_MS;
  this->request_sink_(addr);
#else
  (void) slot;
#endif
}

void PortallBT::forget_speaker_slot(uint8_t slot) {
#if defined(CONFIG_BT_BLUEDROID_ENABLED)
  if (!this->profiles_up_) {
    ESP_LOGW(TAG, "nothing to forget yet -- no dongle has answered");
    return;
  }
  if (slot >= this->remembered_sinks_.count) {
    ESP_LOGW(TAG, "no speaker is remembered in slot %u, so there is nothing to forget", (unsigned) slot + 1);
    return;
  }
  const uint8_t *addr = this->remembered_sinks_.addr[slot];
  if (this->remembered_.has_sink && memcmp(addr, this->remembered_.sink, 6) == 0) {
    this->forget_one(true);  // the one playing: hung up first, as ever
    return;
  }
  char text[18];
  say_addr(text, addr);
  esp_bd_addr_t target;
  memcpy(target, addr, 6);
  // Not the one playing, so not connected -- but hung up anyway if it is, for
  // the reason forget_one gives about a bond removed under a live link.
  if (this->a2dp_open_ && memcmp(this->open_sink_, addr, 6) == 0)
    this->drop_link_to_(addr, true);
  esp_bt_gap_remove_bond_device(target);
  if (memcmp(this->sink_want_, addr, 6) == 0)
    memset(this->sink_want_, 0, 6);
  this->drop_sink_(slot);
  ESP_LOGI(TAG, "forgot the speaker %s -- link key and role both", text);
#else
  (void) slot;
#endif
}

std::string PortallBT::describe_speaker(uint8_t slot) const {
#if defined(CONFIG_BT_BLUEDROID_ENABLED)
  if (slot >= this->remembered_sinks_.count)
    return "none";
  const uint8_t *addr = this->remembered_sinks_.addr[slot];
  const bool playing_one = this->remembered_.has_sink && memcmp(addr, this->remembered_.sink, 6) == 0;
  if (playing_one) {
    const bool open = this->a2dp_open_ && memcmp(this->open_sink_, addr, 6) == 0;
    return this->describe_device_(addr, this->sink_names_[slot][0] != '\0' ? this->sink_names_[slot] : this->sink_name_,
                                  open);
  }
  char text[18];
  say_addr(text, addr);
  const char *name = this->sink_names_[slot];
  return name[0] != '\0' ? std::string(name) + " (" + text + ") not in use" : std::string(text) + " not in use";
#else
  (void) slot;
  return "none";
#endif
}

}  // namespace portall_bt
}  // namespace esphome

#endif  // USE_ESP32
