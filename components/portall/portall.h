// SPDX-License-Identifier: MIT
// Copyright (c) 2024-2026 youkorr
// Part of Portall: https://github.com/youkorr/esphome_esp-video
#pragma once

#include "esphome/core/component.h"
#include "esphome/core/automation.h"
#include "esphome/core/defines.h"
#include "esphome/components/display/display.h"
#ifdef USE_TOUCHSCREEN
#include "esphome/components/touchscreen/touchscreen.h"
#endif
#ifdef USE_SPEAKER
#include "esphome/components/speaker/speaker.h"
#endif
#ifdef USE_BUTTON
#include "esphome/components/button/button.h"
#endif
#ifdef USE_LVGL
#include <lvgl.h>
#include <functional>
#include <vector>
#endif

#ifdef USE_PORTALL_VIDEO_TEST
#include "../portall_carplay/video_test.h"
#endif
#include <atomic>
#include <cstdint>

#if __has_include("esphome/components/mipi_dsi/mipi_dsi_direct.h")
#include "esphome/components/mipi_dsi/mipi_dsi_direct.h"
#define PORTALL_HAS_DIRECT_PANEL 1
#else
#define PORTALL_HAS_DIRECT_PANEL 0
#endif

/* What a PCM payload carries, and what the USB audio class is configured for:
 * the two must agree, because they share one speaker and one block buffer.
 * Mono because these panels have one speaker and it halves what the network
 * carries -- 48 kHz of 16-bit mono is 96 KiB/s beside a picture that can want
 * two megabytes. */
#define PORTALL_AUDIO_RATE 48000
#define PORTALL_AUDIO_BITS 16
#define PORTALL_AUDIO_CHANNELS 1
/* What a network payload MAY carry. A sender asked for stereo says so in the
 * PCM header's width field (0, which every sender before it sends, means one),
 * and the speaker is re-told the shape when it changes -- so stereo is chosen
 * in ONE place, the add-on, and nothing on the board has to agree with it. The
 * USB audio class stays at PORTALL_AUDIO_CHANNELS. */
#define PORTALL_AUDIO_MAX_CHANNELS 2

extern "C" {
#include "sdkconfig.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "driver/jpeg_decode.h"
#include "driver/ppa.h"
/* `usb: false` leaves TinyUSB out of the build entirely, so this header does
 * not exist to be found. usb_descriptors.h stays either way: it carries the
 * udisp wire format, which is what arrives over the network as well. Every
 * `#if CFG_TUD_...` below reads as 0 without it, which is exactly right -- no
 * digitizer, no sound card, no drive. */
#if CONFIG_USB_DISPLAY_DEVICE
#include "tusb.h"
#endif
#include "usb_descriptors.h"
}

namespace esphome {
namespace portall {

/// Contacts carried back to the network sender in one message. The same five a
/// digitizer reports over HID, so neither path is the narrower one.
static constexpr uint8_t UDISP_NET_TOUCH_MAX = 5;

/* Key presses waiting to go back to the sender. Eight, because a remote is
   somebody pressing a button and not a stream -- and because a full queue
   drops its OLDEST, the same rule the touch queue and portall_bt's report
   queue live under. Here it is milder than for a finger: there is no release
   to lose, since one press crosses as one message. What it protects against
   is a button held down against a link that has gone away. */
static constexpr uint8_t UDISP_NET_KEY_QUEUE = 8;

/**
 * @brief Turns the ESP32-P4 into a second monitor for a PC over USB.
 *
 * USB has no standard display class, so this is Espressif's udisp protocol: a
 * vendor interface over which a PC application pushes JPEG-encoded frames of a
 * screen region. Each frame is decoded by the P4's hardware JPEG decoder and
 * drawn to an ESPHome display.
 *
 * The PC side is not optional and is not part of this component -- see the
 * windows_driver directory of Espressif's usb_extend_screen example.
 */
class Portall : public Component
#ifdef USE_TOUCHSCREEN
    ,
                   public touchscreen::TouchListener
#endif
{
 public:
  void setup() override;
  void loop() override;
  void dump_config() override;
  // After the display, whose panel this draws into.
  float get_setup_priority() const override { return setup_priority::LATE; }

  void set_display(display::Display *display) { this->display_ = display; }
  void set_resolution(uint16_t width, uint16_t height) {
    this->width_ = width;
    this->height_ = height;
  }
  /// The size the host actually draws on, when that is smaller than the panel.
  ///
  /// Rendering at the panel's size and sending it is not the only option. The
  /// machine at the other end pays for every pixel four times over -- painting
  /// it, encoding it, comparing it with the last one, encoding it again -- and
  /// the accelerator on this board can scale a picture up for nothing, being a
  /// DMA engine that is otherwise idle. So the host may draw smaller and say
  /// so, and what arrives is stretched to the panel on the way to it.
  void set_render_resolution(uint16_t width, uint16_t height) {
    this->render_width_ = width;
    this->render_height_ = height;
  }
  void set_frame_buffers(uint8_t count) { this->frame_buffer_count_ = count; }
  /// How many pictures may be decoded and not yet drawn: 2 lets the JPEG
  /// engine decode the next picture while the display is still copying this
  /// one, which is what Espressif's own usb_extend_screen does; 1 is the board
  /// as it was, decode then draw then decode. The second costs one decoded
  /// panel of PSRAM, taken at boot.
  void set_decode_buffers(uint8_t count) { this->decode_buffers_ = count; }
  void set_panel_buffers(bool enabled) { this->panel_buffers_requested_ = enabled; }
  void set_max_frame_bytes(size_t bytes) { this->max_frame_bytes_ = bytes; }
  /// Also enforced here, not only advertised: a host that ignores the figure
  /// otherwise spends this board's whole budget on frames it cannot draw.
  void set_max_fps(uint8_t fps) { this->min_frame_interval_ms_ = fps > 0 ? 1000u / fps : 0; }
  /// Clockwise, in degrees; 0, 90, 180 or 270. Done by the P4's pixel-processing
  /// accelerator, so it costs no CPU.
  void set_rotation(uint16_t degrees) { this->rotation_ = degrees; }
  // How much the accelerator moves per burst. Measured in this author's LVGL
  // work on the same silicon: a 64-byte burst leaves more external-memory
  // bandwidth for the MIPI-DSI controller's own fetch of the framebuffer,
  // which is the thing this competes with; a 128-byte burst gets the
  // accelerator through its own work faster. Which one wins depends on how
  // much of the panel is being redrawn, so it is measured rather than
  // assumed -- the stats line reports the time spent in the accelerator.
  void set_ppa_burst(uint16_t bytes) { this->ppa_burst_ = bytes; }
  /* 16 or 24, read at codegen off the display's own `color_depth:` so the two
   * cannot disagree. At 24 the decoder writes RGB888 and the display is drawn
   * in 16 million colours; at 16, RGB565, where a dark gradient shows as bands. */
  void set_color_depth(uint8_t bits) { this->bytes_per_pixel_ = bits == 24 ? 3 : 2; }
  /// TCP port to accept frames on, in addition to the USB interface. Zero
  /// leaves the board USB-only.
  void set_port(uint16_t port) { this->port_ = port; }
  void set_audio_port(uint16_t port) { this->audio_port_ = port; }
  /// The PC-side sender, compiled in so the board can hand it over on a
  /// read-only drive instead of sending the user to find it.
  void set_sender_script(const uint8_t *data, size_t length) {
    this->sender_script_ = data;
    this->sender_script_len_ = length;
  }

#ifdef USE_SPEAKER
  void set_speaker(speaker::Speaker *speaker) { this->speaker_ = speaker; }
  /* One buffer of PCM for the speaker, from whichever way it arrived: the USB
   * audio class, or a UDISP_TYPE_PCM payload off the socket. The two differ
   * only in how the bytes got here -- the blocking, the volume and the
   * underrun handling below are the same work either way, and were written
   * once for USB before there was another way in. */
  void on_audio_samples(const uint8_t *data, size_t length, uint8_t channels = PORTALL_AUDIO_CHANNELS,
                        uint32_t rate = PORTALL_AUDIO_RATE);
  /* The rate this panel's speaker chain takes, from sample_rate: in the YAML.
   * The board asks the sender for it ('A' on the return channel) and plays
   * only sound that arrives at it, so a mixer running at 44100 is never fed
   * 48000 -- which is what used to need a resampler on the panel. */
  void set_sample_rate(uint32_t rate) { this->sample_rate_ = rate; }
  /* Both ways in share one volume. on_usb_audio_volume is the USB class's
   * callback and set_audio_volume is what everything else calls -- the number
   * entity, the action, and anything added later. */
  void set_audio_volume(float volume);
  void on_usb_audio_volume(float volume) { this->set_audio_volume(volume); }
  void on_usb_audio_mute(bool muted);
  float get_audio_volume() const { return this->audio_volume_; }
#endif

#ifdef USE_TOUCHSCREEN
  void set_touchscreen(touchscreen::Touchscreen *touchscreen) { this->touchscreen_ = touchscreen; }
  // Every poll of the touch screen, with all contacts currently down. Touches
  // go two ways at once where both are available: to the host as HID, which is
  // what makes a USB-attached panel a real digitizer, and back up the network
  // socket to whoever is sending the picture, which is what makes a dashboard
  // rendered elsewhere pressable here.
  void update(const touchscreen::TouchPoints_t &points) override;
  void release() override;
#endif
#ifdef USE_LVGL
  /// Draw into an LVGL canvas instead of onto the display. A TEST, asked for
  /// as "on fait un test si ca va pas on revient": the picture becomes one
  /// widget in a layout the YAML controls, and LVGL composes and flushes it.
  /// Nothing here touches the display in this mode -- LVGL owns it.
  void set_canvas(lv_obj_t *canvas) { this->canvas_ = canvas; }
  /// The `rotation:` of the lvgl: block, read at codegen. LVGL draws the canvas
  /// in its own turned coordinates and the touchscreen reports the glass's, so
  /// a contact has to be turned the same way before it can be placed on it.
  void set_canvas_rotation(uint16_t degrees) { this->canvas_rotation_ = degrees; }
  /// Pauses and resumes the lvgl component, emitted into main.cpp at codegen
  /// as a call to its set_paused(), so this header needs none of that
  /// component's. What it is for is the video mode below: Espressif's own
  /// answer to video beside LVGL -- "Dummy Draw" in esp_lvgl_adapter -- is to
  /// stop LVGL and write to the display directly, and ESPHome's lvgl already
  /// has the stop. A TEST, like the rest of canvas mode.
  void set_lvgl_pause(std::function<void(bool)> pause) { this->lvgl_pause_ = std::move(pause); }
#endif

  /// Fired from the loop when the host starts and stops sending sound. What a
  /// board has to do about that is its own business -- switch an amplifier on,
  /// stand a wake word down off a shared I2S bus -- and none of it belongs
  /// here.
  void set_audio_start_trigger(Trigger<> *trigger) { this->audio_start_trigger_ = trigger; }
  void set_audio_stop_trigger(Trigger<> *trigger) { this->audio_stop_trigger_ = trigger; }

  // Called from TinyUSB's receive callback; see the .cpp for why this is
  // reachable from C.
  void on_vendor_rx(uint8_t itf);
  /// One chunk of the host's stream, whatever carried it here.
  ///
  /// may_wait says whether this transport can be made to slow down. A socket
  /// can: stop reading it and the sender blocks, which costs a moment and
  /// loses nothing. A USB endpoint cannot -- the host writes whether or not
  /// anyone is listening -- so there the only answer to a full queue is to
  /// throw the frame away.
  void feed_(const uint8_t *data, size_t len, bool may_wait = false);
  /// Set when the host selects a configuration, which it only does once a
  /// driver has claimed the device.
  void set_configured() { this->configured_ = true; }

  /// Tell whoever is sending the picture whether anyone can see it.
  ///
  /// Turning the backlight off saves the most power on its own, but the
  /// sender goes on encoding and the board goes on decoding for a screen
  /// nobody is looking at. Saying so lets the sender stop, and stops the
  /// traffic with it. The connection stays up either way -- it is the
  /// pictures that pause, not the link.
  void set_awake(bool awake);
  bool is_awake() const { return !this->asleep_; }

  /// Ask whoever is sending the picture to go back to this panel's own page.
  ///
  /// The way back could not be a button on the page -- a panel has no Back
  /// button and a site playing full screen swallows whatever the page is
  /// given -- so it has been a gesture decided in the sender. This is the
  /// other half: anything in the YAML can ask for it, which means a physical
  /// button, a Home Assistant automation, a presence sensor or a voice
  /// command, none of which need a finger on the glass at all.
  ///
  /// Like set_awake this only TELLS the sender. Nothing on the board changes.
  ///
  /// This documentation outlived its function by several releases: the
  /// portall.home action was removed as unused, and both this comment and the
  /// member's own down in the protected section were left describing something
  /// that no longer existed. A remote with a Back button is what wants it, so
  /// it is back rather than tidied away.
  void ask_home();

#ifdef USE_PORTALL_VIDEO_TEST
  void start_video_test();
  bool video_test_running() const { return trial_.running(); }
  void stop_video_test() { trial_.cancel(); }
  const char *video_test_status() const { return trial_.status(); }
#endif

  /// One key press, as the HID usage the device itself reported.
  ///
  /// WHY A USAGE AND NOT A KEY NAME, which is the whole design decision here:
  /// what is on the other end of this socket is a BROWSER, and the names a
  /// browser knows ("ArrowDown", "Enter") are the browser's vocabulary rather
  /// than the board's. Sending the usage keeps ONE table, in the sender's
  /// Python, where it can be corrected without reflashing a panel -- the same
  /// split every other part of this project already makes: the board carries,
  /// the sender knows what a page is.
  ///
  /// A press, not a down and an up. A remote button is a press, and holding
  /// one to repeat is not something a grid of tiles needs; leaving the pair
  /// out means nothing can be left held down by a message that went missing.
  void send_key(uint16_t usage_page, uint16_t usage);

  /// The same two, for a key somebody PRESSED -- a remote, a gamepad, a
  /// keyboard or a button in Home Assistant -- rather than one a YAML asked
  /// for. Two things differ, and both are the touch's rules:
  ///
  ///  - on_key: runs first, so a YAML can light the screen and restart its
  ///    timeout the way on_touch does. Without it a household driving the
  ///    launcher from the sofa watched the screen go dark under the remote,
  ///    because only a finger ever restarted the timer.
  ///  - on a DARK panel the key goes no further. It is the key that wakes the
  ///    panel, and it must not also act on a page nobody could see -- the
  ///    same reason the tap that wakes a panel presses nothing.
  void press_key(uint16_t usage_page, uint16_t usage);
  void press_home();
  void add_on_key_trigger(Trigger<> *trigger) { this->key_triggers_.push_back(trigger); }

 protected:
  /// Runs on_key and says whether the press may go on to the page.
  bool note_press_();
  std::vector<Trigger<> *> key_triggers_;

  /// One frame in flight: a compressed frame being filled by USB, or a full one
  /// waiting to be decoded.
  struct Frame {
    uint8_t *data{nullptr};
    size_t capacity{0};
    size_t received{0};
    size_t total{0};
    // Where on the panel this rectangle goes. A sender that redraws everything
    // sends the whole panel at 0,0; an indirect display driver sends only what
    // changed, which is most of the reason it is faster.
    uint16_t x{0};
    uint16_t y{0};
    uint16_t width{0};
    uint16_t height{0};
    // Which picture this rectangle belongs to. A sender that redraws only what
    // changed sends several rectangles carrying the same identifier, and they
    // have to be admitted or turned away together.
    uint16_t id{0};
    // Whether the transport this arrived on can be told to slow down. One that
    // can is never worth dropping a frame from: waiting says the same thing
    // and keeps the picture.
    bool paced{false};
  };

  // Decodes whatever the USB side has finished and draws it. Runs on its own
  // task: at the frame rates this is built for, ESPHome's loop is nowhere near
  // often enough, and a JPEG decode plus a full-panel blit is far too much to
  // put in front of every other component.
  static void decode_task(void *param);
  void run_decode_task();

  // Turns and scales the decoded frame into rot_buffer_ with the P4's
  // pixel-processing accelerator. Nothing here touches the CPU: it is a DMA
  // engine that reads one buffer and writes the other, and it does the turn
  // and the scale in the same pass. The name predates the scaling.
  bool rotate_(const Frame &frame, const uint8_t *decoded, uint16_t padded_width, uint16_t padded_height);
  bool allocate_rotation_();

  // The decode and the draw, overlapped -- pipeline.cpp. A decoded picture
  // waiting for the display: the rectangle as it was sent, and which of the
  // decode buffers holds it.
  struct Drawing {
    Frame frame;
    uint8_t *pixels{nullptr};
    uint16_t padded_width{0};
    uint16_t padded_height{0};
  };
  // Takes the second decode buffer and starts the draw task. False leaves the
  // board decoding and drawing one after the other, on the decode task, as it
  // always did -- canvas mode, decode_buffers: 1, or no PSRAM for it.
  bool start_pipeline_();
  static void draw_task(void *param);
  void run_draw_task();
  // A decode buffer nothing is reading. Waits for the display when both are
  // taken, which is the pipeline's flow control.
  uint8_t *take_decode_buffer_();
  // A buffer whose decode failed, back to the free ones.
  void give_back_(uint8_t *buffer);
  // A decoded picture to the draw task, or drawn here when there is none.
  void hand_over_(const Frame &frame, uint8_t *decoded, uint16_t padded_width, uint16_t padded_height);
  // Plain mode's draw: turn or scale it if asked, then onto the display.
  void draw_decoded_(const Frame &frame, const uint8_t *decoded, uint16_t padded_width, uint16_t padded_height);
  void setup_panel_buffers_();
  uint8_t *acquire_panel_frame_(const Frame &frame, size_t &room);
  void cancel_panel_frame_(uint8_t *buffer);
  void present_panel_frame_(const Frame &frame, uint8_t *buffer);
  // Counts a picture drawn, whichever way it was drawn.
  void note_drawn_(const Frame &frame, uint16_t x, uint16_t y, uint16_t w, uint16_t h);
  // The five-second line. Called by whichever task finishes a picture.
  void report_stats_();
  /// Where a rectangle sent for the unrotated panel lands once the panel is
  /// turned. Also swaps the size on a quarter turn.
  void place_(const Frame &frame, uint16_t &x, uint16_t &y, uint16_t &w, uint16_t &h) const;
  // Lays the sender out as a FAT12 volume for the mass-storage interface to
  // serve. Defined in sender_drive.cpp, and compiled away with it.
  void setup_sender_drive_();
  // Defined in network.cpp: listens for a sender and feeds it to feed_().
  void setup_network_();
#ifdef USE_TOUCHSCREEN
  /// Queue one contact set for the network sender, if one is connected.
  void queue_touch_(const touchscreen::TouchPoints_t &points);
#endif
  /// Everything waiting to go back up the socket: contacts, and whether the
  /// panel is awake.
  void send_queued_messages_(int client);
  static void network_task(void *param);
  void run_network_task();
#ifdef USE_SPEAKER
  static void audio_network_task(void *param);
  void run_audio_network_task();
#endif
  /// Forget a half-received frame, so the next sender's first header is not
  /// read out of the middle of the last one's payload.
  void reset_stream_();
#ifdef USE_SPEAKER
  // Defined in audio.cpp. The first two are the shared half and are compiled
  // whenever there is a speaker; setup_uac_ is the USB half and is not.
  void setup_speaker_();
  void flush_audio_block_();
#if CFG_TUD_AUDIO
  void setup_uac_();
#endif
#endif
#ifdef USE_TOUCHSCREEN
  // Defined in touch.cpp, and compiled away with it.
  void setup_touch_();
#endif
#if CFG_TUD_HID
  bool send_touch_report_(const udisp_touch_report_t &report);
  void retry_release_();
#endif

  bool allocate_frames_();
  Frame *take_empty_(uint32_t wait_ms = 0);
  void queue_filled_(Frame *frame);
  bool append_(Frame *frame, const uint8_t *data, size_t len);

#ifdef USE_LVGL
  // The canvas mode. The draw buffer is LVGL's, set by the lvgl component's
  // own setup, so it is fetched from loop() the first time rather than here in
  // setup(), where it may not exist yet. The decode task only ever reads the
  // pointer; loop() is the only thing that calls into LVGL, which is not
  // thread safe -- the decode task copies pixels and marks an area, and the
  // loop tells LVGL about the area.
  void canvas_tick_();
  void copy_to_canvas_(const uint8_t *pixels, uint16_t x, uint16_t y, uint16_t w, uint16_t h,
                       uint16_t src_stride_px);
  lv_obj_t *canvas_{nullptr};
  uint16_t canvas_rotation_{0};
  std::atomic<lv_draw_buf_t *> canvas_buf_{nullptr};
  bool canvas_refused_{false};
  portMUX_TYPE canvas_lock_ = portMUX_INITIALIZER_UNLOCKED;
  bool canvas_dirty_{false};
  lv_area_t canvas_dirty_area_{};
  // Flow control. Set by the loop when it hands LVGL an area, cleared by
  // LVGL's REFR_READY on the same thread once that area has been rendered and
  // flushed; the decode task waits on it before it starts copying a NEW
  // picture. Without it the decoder copies 1.5 MB pictures at the rate they
  // arrive while LVGL renders, rotates and flushes each of them in turn --
  // measured on a Tab5 under a video: operations of the lvgl loop running for
  // one to three and a half seconds, then the task watchdog.
  void canvas_wait_(uint16_t picture);
  static void canvas_rendered_(lv_event_t *event);
  std::atomic<bool> canvas_inflight_{false};
  uint16_t canvas_picture_{0xFFFF};
  uint32_t canvas_wait_ms_{0};
  // Zero copy, the way lvgl_camera_display shows a camera: two canvas-sized
  // buffers from the decoder's own allocator, and LVGL is given whichever one
  // is FRONT. A whole-canvas picture -- every picture of a video -- is decoded
  // straight into the BACK one and the loop swaps them, so neither the 32-35
  // ms copy nor waiting for LVGL before decoding is left: the decoder fills
  // the back while LVGL draws the front. A partial rectangle still goes
  // through rgb_buffer_ and is copied into the front, as before; the next
  // whole picture replaces everything anyway. If the pair cannot be
  // allocated the mode falls back to copying into LVGL's own buffer.
  bool allocate_canvas_pair_();
  bool canvas_settle_();
  uint8_t *canvas_back_() const { return this->canvas_pair_[this->canvas_front_ ^ 1]; }
  void canvas_publish_();
  bool canvas_zero_copy_() const { return this->canvas_buf_.load() == &this->canvas_shown_; }
  uint8_t *canvas_pair_[2]{nullptr, nullptr};
  size_t canvas_pair_len_{0};
  lv_draw_buf_t canvas_shown_{};
  // The decode task's side: which buffer is (or is about to be) FRONT.
  uint8_t canvas_front_{0};
  // Set by the decode task to the buffer it wants shown, taken by the loop.
  // -1 is nothing waiting. Nothing is written into either buffer while a
  // swap is waiting: the front is about to stop being the front.
  std::atomic<int8_t> canvas_swap_{-1};
  std::atomic<uint32_t> canvas_swaps_{0};  // counted on the loop, read and cleared by the decoder

  // Video mode. Measured on a Tab5: with the copy gone, a whole canvas still
  // came out at 7.9 pictures a second, the decoder waiting 902 ms of every
  // second for LVGL to redraw the canvas, turn the screen and flush it. So
  // while whole pictures stream, LVGL is paused and each picture goes to the
  // display the way plain mode sends it -- decoded, turned by this
  // component's own accelerator pass, drawn -- and it is still decoded INTO
  // the canvas, so LVGL has the latest one when it resumes. Only one of the
  // two ever writes to the display: the decoder draws only once the loop has
  // paused LVGL, and stops before it asks for LVGL back.
  //
  //   OFF -> ENTERING   decoder: whole pictures are streaming
  //   ENTERING -> ON    loop: LVGL paused, canvas placement read
  //   ON -> LEAVING     decoder: nothing whole for VIDEO_LEAVE_MS; the latest
  //                     picture is published for LVGL
  //   LEAVING -> OFF    loop: that picture swapped in, LVGL resumed
  enum : uint8_t { VIDEO_OFF, VIDEO_ENTERING, VIDEO_ON, VIDEO_LEAVING };
  void video_tick_();
  void video_note_(bool whole);
  void video_check_leave_();
  bool video_draw_(const uint8_t *src, uint16_t src_w, uint16_t src_h, uint16_t x, uint16_t y, uint16_t w,
                   uint16_t h);
  void copy_into_back_(const uint8_t *pixels, uint16_t x, uint16_t y, uint16_t w, uint16_t h,
                       uint16_t src_stride_px);
  std::function<void(bool)> lvgl_pause_;
  std::atomic<uint8_t> video_{VIDEO_OFF};
  uint8_t video_run_{0};
  uint32_t video_whole_ms_{0};
  uint32_t video_drawn_{0};
  // Whether the BACK buffer holds the newest picture yet. On entering it holds
  // the one before; a rectangle copied into it then would land on a stale page.
  bool video_back_ready_{false};
  // Where the canvas sits on LVGL's (turned) screen, and that screen's size.
  // Written by the loop before it sets VIDEO_ON, read by the decoder after.
  int32_t video_canvas_x_{0}, video_canvas_y_{0}, video_screen_w_{0}, video_screen_h_{0};
#endif

  display::Display *display_{nullptr};
  uint16_t width_{1024};
  uint16_t height_{600};
  // What the host draws on. Zero until setup(), which fills it in from the
  // panel's own size when nothing else was configured.
  uint16_t render_width_{0};
  uint16_t render_height_{0};
  bool scaling_{false};
  uint8_t frame_buffer_count_{4};
  size_t max_frame_bytes_{128 * 1024};
  uint32_t min_frame_interval_ms_{0};
  // Written by whichever task draws, read by the decoder's rate limit.
  std::atomic<uint32_t> last_draw_ms_{0};
  // The picture the rate limiter last let through and the one it last turned
  // away, so a picture split into several rectangles is not half drawn. The
  // protocol's identifier is ten bits, so 0xFFFF is a value no frame has.
  uint16_t drawing_frame_id_{0xFFFF};
  uint16_t gated_frame_id_{0xFFFF};
  uint16_t port_{0};
  uint16_t audio_port_{0};
#ifdef USE_SPEAKER
  // Odd generation = active video connection, even = disconnected.
  std::atomic<uint32_t> net_generation_{0};
  std::atomic<uint32_t> net_peer_ip_{0};
  std::atomic<bool> split_audio_active_{false};
  std::atomic<uint32_t> split_audio_tick_{0};
  Mutex audio_lock_;
#endif
  /* Whether a sender has ever connected. Written by the network task and read
   * by the loop, which is why it is volatile: it is a one-way latch and no
   * decision hangs on catching it the same millisecond. It exists so the
   * "nothing has claimed this device" line below can tell an unfed panel from
   * one that is simply being fed the other way. */
  volatile bool net_client_seen_{false};
#ifdef USE_TOUCHSCREEN
  // Touches travel back to whoever is sending the picture, so a dashboard
  // rendered elsewhere can be pressed here. The touchscreen reports on
  // ESPHome's loop and the socket is written from the network task, so they
  // meet in a queue rather than touching the same descriptor.
  QueueHandle_t touch_queue_{nullptr};
  /// Board to sender: 'T', a contact count, then that many id/x/y triples.
  struct TouchEvent {
    uint8_t count;
    uint8_t id[UDISP_NET_TOUCH_MAX];
    uint16_t x[UDISP_NET_TOUCH_MAX];
    uint16_t y[UDISP_NET_TOUCH_MAX];
  };
  // The last set queued, so a finger resting still is not sent fifty times a
  // second saying the same thing.
  TouchEvent last_touch_{};
  bool last_touch_valid_{false};
#endif
  // feed_() is reachable from the USB task and the network one at once.
  Mutex feed_lock_;
  // Whether the panel is showing anything to anybody, and whether the sender
  // has been told. Written from the loop, read from the network task.
  std::atomic<bool> asleep_{false};
  std::atomic<bool> status_pending_{false};
#ifdef USE_PORTALL_VIDEO_TEST
  portall_carplay::video::Trial trial_{};
  const char *run_video_test_();
#endif
  /* Written by the loop when the action plays and read by the network task,
     which is why it is volatile: it is a one-way latch and no decision hangs
     on catching it the same millisecond. It stays set while no sender is
     connected, so a panel asked to go home before one arrives goes home when
     it does. */
  volatile bool home_pending_{false};
  /* Set when a sender is accepted: the first thing it is told is the rate
     this panel wants its sound at. Same one-way latch as the two above. */
  volatile bool rate_pending_{false};
  /* Set when a sender is accepted too: the colour depth this panel draws in,
     so the sender knows whether a still picture is worth dithering. */
  volatile bool depth_pending_{false};

  /* Keys meet the network task the way contacts do: the action plays on
     ESPHome's loop and the socket is written from the network task, so they
     do not touch the same descriptor. */
  struct KeyEvent {
    uint16_t page;
    uint16_t usage;
  };
  QueueHandle_t key_queue_{nullptr};

  Frame *frames_{nullptr};
  QueueHandle_t empty_queue_{nullptr};
  QueueHandle_t filled_queue_{nullptr};
  // The frame the receive callback is currently filling, or null between frames.
  Frame *current_{nullptr};
  // Set when a frame arrived with no buffer free: its payload is counted out
  // and thrown away rather than being mistaken for a header.
  size_t skipping_{0};
  // A header being gathered. It arrives whole in a USB transfer and in pieces
  // over TCP, where a read boundary falls wherever it likes.
  uint8_t header_buf_[sizeof(udisp_frame_header_t)]{};
  size_t header_len_{0};

  jpeg_decoder_handle_t jpeg_{nullptr};
  // 2 for RGB565, 3 for RGB888: what one decoded pixel takes in every buffer
  // below, and what the display is drawn with.
  uint8_t bytes_per_pixel_{2};
  // Decoded pixels, handed to the display. The decoder writes whole 16x16
  // minimum coded units, so this is sized for the resolution rounded up to a
  // multiple of 16 on both axes, not for the resolution itself.
  uint8_t *rgb_buffer_{nullptr};
  size_t rgb_buffer_len_{0};
  uint16_t padded_width_{0};
  uint16_t padded_height_{0};
  // The second decode buffer and the queues between the two tasks, when the
  // pipeline runs. spare_queue_ holds the decode buffers nothing is reading;
  // draw_queue_ the decoded pictures waiting for the display, in the order
  // they arrived. Two of each, so neither send can ever find its queue full.
  uint8_t decode_buffers_{2};
  bool pipelined_{false};
  uint8_t *rgb_spare_{nullptr};
  QueueHandle_t spare_queue_{nullptr};
  QueueHandle_t draw_queue_{nullptr};
  // A direct frame must wait until earlier rectangle blits and their stats
  // are finished, before it can change the panel driver's target buffer.
  std::atomic<uint32_t> draws_queued_{0}, draws_finished_{0};
  bool panel_buffers_requested_{false};
  bool panel_buffers_active_{false};
  uint32_t panel_frames_{0}, panel_wait_us_{0};
#if PORTALL_HAS_DIRECT_PANEL
  const mipi_dsi::DirectPanel *direct_panel_{nullptr};
#endif

  // Rotation, for a panel that is not mounted the way the host sends its
  // frames. Null client means none was asked for and nothing is allocated.
  uint16_t rotation_{0};
  uint16_t ppa_burst_{64};
  ppa_client_handle_t ppa_client_{nullptr};
  uint8_t *rot_buffer_{nullptr};
  size_t rot_buffer_len_{0};
  // What ends up on the panel: the frame size, with the axes swapped by a
  // quarter turn.
  uint16_t out_width_{0};
  uint16_t out_height_{0};

  Trigger<> *audio_start_trigger_{nullptr};
  Trigger<> *audio_stop_trigger_{nullptr};
  // Written from the audio task, read from the loop: the triggers run
  // automations, which belong to the loop and nowhere else.
  volatile uint32_t last_audio_ms_{0};
  bool audio_active_{false};

  const uint8_t *sender_script_{nullptr};
  size_t sender_script_len_{0};

#ifdef USE_SPEAKER
  speaker::Speaker *speaker_{nullptr};
  float audio_volume_{1.0f};
  bool audio_muted_{false};
  bool logged_first_audio_{false};
  // The host's packets are gathered here before the speaker sees them; see
  // audio.cpp for why they arrive far too small to hand over one at a time.
  uint8_t *audio_block_{nullptr};
  size_t audio_block_size_{0};
  size_t audio_block_used_{0};
  size_t last_packet_len_{0};
  uint32_t audio_resyncs_{0};
  // Whether the speaker has EVER taken a byte. It is the whole difference
  // between a speaker that is behind and one that is refusing the stream, and
  // the two need opposite things done about them.
  bool audio_ever_accepted_{false};
  // Buffers the speaker would not take whole. A few are normal at the start of
  // a stream; a steady stream of them is the board not keeping up.
  uint32_t audio_underruns_{0};
  // A speaker that will not even stay started. Counted in blocks refused
  // while it was not running, and answered by leaving it alone for a while
  // rather than starting it again fifty times a second -- see audio.cpp.
  uint32_t audio_refusals_{0};
  uint32_t audio_hold_until_ms_{0};
  uint32_t audio_hold_ms_{0};
  // How much of a UDISP_TYPE_PCM payload is still to come. The parser's fourth
  // state, and the only one that hands its bytes straight on rather than
  // gathering them: samples are a stream, so a payload split across two reads
  // is two writes to the speaker and nothing else.
  size_t audio_want_{0};
  // How many channels the payload being read carries, from its header.
  uint8_t pcm_channels_{PORTALL_AUDIO_CHANNELS};
  // How many the speaker was last told to expect.
  uint8_t audio_channels_{PORTALL_AUDIO_CHANNELS};
  bool logged_bad_channels_{false};
  // The rate the payload being read carries, from its header's height.
  uint32_t pcm_rate_{PORTALL_AUDIO_RATE};
  // The rate asked for, and since when sound has arrived at another one.
  uint32_t sample_rate_{PORTALL_AUDIO_RATE};
  uint32_t rate_mismatch_since_ms_{0};
  bool logged_rate_mismatch_{false};
#endif

#ifdef USE_TOUCHSCREEN
  touchscreen::Touchscreen *touchscreen_{nullptr};
#endif
#if CFG_TUD_HID
  // A release the host has not been told about yet. Losing a press costs one
  // poll; losing a release leaves a finger down forever.
  bool release_pending_{false};
#endif

  // Reported on an interval, like the camera components.
  uint32_t frames_drawn_{0};
  uint32_t frames_dropped_{0};
  // Why they were dropped. A single total says something is wrong without
  // saying what, and the three causes have nothing to do with each other: no
  // free buffer is the decoder falling behind, a decode failure is the frame
  // itself, a rotation failure is the accelerator.
  uint32_t dropped_no_buffer_{0};
  uint32_t dropped_too_soon_{0};
  uint32_t dropped_decode_{0};
  uint32_t dropped_rotate_{0};
  // The last rectangle drawn, which is not the panel once a driver sends only
  // what changed.
  uint16_t last_frame_w_{0};
  uint16_t last_frame_h_{0};
  uint32_t draw_us_{0};
  // Of draw_us_, the part spent inside the accelerator itself.
  uint32_t ppa_us_{0};
  // The JPEG engine's time, which us/draw never counted: nothing said how a
  // picture's time split between decoding it and drawing it, so nothing said
  // whether overlapping the two could buy anything. Written by the decoder and
  // read by the draw task, hence atomic.
  std::atomic<uint32_t> decode_us_{0};
  std::atomic<uint32_t> frames_decoded_{0};
  // How long the decoder stood waiting for a free decode buffer: near a second
  // a second is the display setting the pace, near zero the decode or the
  // network.
  std::atomic<uint32_t> decode_waited_us_{0};
  uint32_t stats_since_ms_{0};
  // The last frame rate reported, so a steady stream is not restated every five
  // seconds for as long as it runs.
  float last_fps_{0.0f};
  bool logged_stats_{false};
  bool was_dropping_{false};
  bool logged_first_frame_{false};
  // One-shots so a wrong-sized sender and a silent bus are distinguishable
  // without turning the log into a per-packet trace.
  bool logged_first_bytes_{false};
  bool logged_bad_header_{false};
  bool logged_decode_error_{false};
  bool logged_rotate_error_{false};
  // A device nobody has claimed is never configured, and the only trace of that
  // is a callback that does not happen -- so watch for it not happening.
  bool configured_{false};
  bool logged_unclaimed_{false};
  uint32_t started_ms_{0};
  // How much external RAM this component took at boot, measured rather than
  // added up from the sizes above -- the JPEG driver's own allocator rounds to
  // cache lines and the speaker's block buffer is not this file's to size. It
  // is a boot-time figure on purpose: nothing here allocates again once it is
  // running, which is exactly why free PSRAM looks flat in a log while a video
  // plays.
  size_t psram_taken_{0};
};

/// Actions, so the panel's own automations can say when nobody is looking.
///
/// Two classes rather than one with a flag: that is how ESPHome spells a pair
/// of opposites, and it keeps the YAML reading as "portall.sleep" without
/// an argument to get the wrong way round.
template<typename... Ts> class SleepAction final : public Action<Ts...>, public Parented<Portall> {
 public:
  void play(const Ts &...) override { this->parent_->set_awake(false); }
};

template<typename... Ts> class WakeAction final : public Action<Ts...>, public Parented<Portall> {
 public:
  void play(const Ts &...) override { this->parent_->set_awake(true); }
};

/* portall.key and portall.home, which is what a remote or a gamepad presses
   through. The KEY is resolved to its HID usage at codegen, so nothing on the
   board carries a table of names and a YAML never carries a number. */
template<typename... Ts> class KeyAction final : public Action<Ts...>, public Parented<Portall> {
 public:
  void set_usage(uint16_t page, uint16_t usage) {
    this->page_ = page;
    this->usage_ = usage;
  }
  void play(const Ts &...) override { this->parent_->send_key(this->page_, this->usage_); }

 protected:
  uint16_t page_{0};
  uint16_t usage_{0};
};

template<typename... Ts> class HomeAction final : public Action<Ts...>, public Parented<Portall> {
 public:
  void play(const Ts &...) override { this->parent_->ask_home(); }
};

/* One button per direction, so a telephone is the remote.
 *
 * WHY THIS EXISTS RATHER THAN A ROW OF `button:` BLOCKS: there is exactly one
 * portall per board and a remote is always the same seven buttons, so asking
 * a household to write them out -- with an id each, and a usage each -- would
 * be operating a mechanism instead of naming a thing. `remote: true` is the
 * whole of it, and the names and icons come with it.
 *
 * It costs nothing on a panel that does not ask: the entities are built in
 * the validator only when the option is on, so a panel without it carries no
 * button at all.
 *
 * Home is its own flag rather than a reserved usage. A sentinel value inside
 * the usage would be a number meaning two things, which is the shape this
 * component has already been corrected out of once.
 */
#ifdef USE_BUTTON
class RemoteButton final : public button::Button, public Parented<Portall> {
 public:
  void set_usage(uint16_t page, uint16_t usage) {
    this->page_ = page;
    this->usage_ = usage;
  }
  void set_home() { this->home_ = true; }

 protected:
  void press_action() override {
    if (this->home_) {
      this->parent_->press_home();
      return;
    }
    this->parent_->press_key(this->page_, this->usage_);
  }

  uint16_t page_{0};
  uint16_t usage_{0};
  bool home_{false};
};
#endif

#ifdef USE_SPEAKER
/* portall.set_volume, so a template number can own the volume.
 *
 * The component's own `number: platform: portall` follows whatever the sound
 * is currently at, which is right for a volume the host also controls and
 * wrong for the thing people actually want at boot: a slider with
 * restore_value and an initial_value, remembered across restarts. That is how
 * ESPHome does a setting, and a template number can only do it if it has
 * something to call.
 *
 * The value is a fraction, 0 to 1, like every other volume in ESPHome -- and
 * a slider is nearly always 0 to 100, so `!lambda 'return x / 100.0;'` is the
 * line this is written for. Anything outside the range is clamped rather than
 * refused: a volume is not worth failing a boot over, and set_audio_volume
 * says so once when it happens.
 */
template<typename... Ts> class SetVolumeAction final : public Action<Ts...>, public Parented<Portall> {
 public:
  TEMPLATABLE_VALUE(float, volume)

  void play(const Ts &...x) override { this->parent_->set_audio_volume(this->volume_.value(x...)); }
};
#endif

}  // namespace portall
}  // namespace esphome
