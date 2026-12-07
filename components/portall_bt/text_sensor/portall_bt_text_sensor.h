// SPDX-License-Identifier: MIT
// Copyright (c) 2024-2026 youkorr
// Part of Portall: https://github.com/youkorr/esphome_esp-video
#pragma once

#include "esphome/core/component.h"
#include "esphome/core/defines.h"

#ifdef USE_TEXT_SENSOR

#include "esphome/components/text_sensor/text_sensor.h"
#include "../portall_bt.h"

namespace esphome {
namespace portall_bt {

/* What this panel has paired, in Home Assistant rather than in a log.
 *
 * THERE ARE EXACTLY TWO, and that is structural rather than a shortcut.
 * `Remembered` holds one address for a speaker and one for an input device --
 * six bytes each -- because a connection BY ADDRESS is what lets this
 * component reconnect without an inquiry, and an inquiry is what takes the
 * panel's Wi-Fi down. So there is no list to page through: there is a
 * speaker slot and an input slot, and this reports them.
 *
 * It POLLS rather than being pushed to. The two things it reports change on
 * somebody else's task -- Bluedroid's -- and a text sensor published from
 * there would be a cross-task publish for a line that nobody reads faster
 * than they can look at a screen. Ten seconds is below noticing and costs a
 * string comparison.
 */
class PortallBTTextSensor : public text_sensor::TextSensor, public PollingComponent {
 public:
  void dump_config() override;
  float get_setup_priority() const override { return setup_priority::LATE; }

  void set_parent(PortallBT *parent) { this->parent_ = parent; }
  /// true reports the speaker slot, false the input one.
  void set_speaker(bool speaker) { this->speaker_ = speaker; }
  void set_controller(bool controller) { this->controller_ = controller; }
  /// 1 .. MAX_INPUTS reports that one input slot (or, with set_speaker(true),
  /// that one remembered speaker); 0, the list or the speaker playing.
  void set_slot(uint8_t slot) { this->slot_ = slot; }

  void update() override;

 protected:
  PortallBT *parent_{nullptr};
  bool speaker_{true};
  bool controller_{false};
  uint8_t slot_{0};
};

}  // namespace portall_bt
}  // namespace esphome

#endif  // USE_TEXT_SENSOR
