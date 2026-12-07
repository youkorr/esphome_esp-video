// SPDX-License-Identifier: MIT
// Copyright (c) 2024-2026 youkorr
// Part of Portall: https://github.com/youkorr/esphome_esp-video
#include "portall_bt_text_sensor.h"

#ifdef USE_TEXT_SENSOR

#include "esphome/core/log.h"

namespace esphome {
namespace portall_bt {

static const char *const TAG = "portall_bt.text_sensor";

void PortallBTTextSensor::dump_config() {
  LOG_TEXT_SENSOR("", "Portall Bluetooth device", this);
  if (this->controller_)
    ESP_LOGCONFIG(TAG, "  Reporting USB HCI transport status");
  else if (this->speaker_ && this->slot_ != 0)
    ESP_LOGCONFIG(TAG, "  Reporting speaker slot %u", (unsigned) this->slot_);
  else if (this->speaker_)
    ESP_LOGCONFIG(TAG, "  Reporting the speaker");
  else if (this->slot_ != 0)
    ESP_LOGCONFIG(TAG, "  Reporting input slot %u", (unsigned) this->slot_);
  else
    ESP_LOGCONFIG(TAG, "  Reporting every input device");
}

void PortallBTTextSensor::update() {
  if (this->parent_ == nullptr)
    return;
  std::string now;
  if (this->controller_)
    now = this->parent_->describe_controller();
  else if (this->slot_ == 0)
    now = this->parent_->describe_role(this->speaker_);
  else if (this->speaker_)
    now = this->parent_->describe_speaker(this->slot_ - 1);
  else
    now = this->parent_->describe_input(this->slot_ - 1);
  // Only on a change: an unchanged state is still a message on the API
  // connection, and this one is read by somebody glancing at a card.
  if (!this->has_state() || this->state != now)
    this->publish_state(now);
}

}  // namespace portall_bt
}  // namespace esphome

#endif  // USE_TEXT_SENSOR
