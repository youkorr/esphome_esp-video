# SPDX-License-Identifier: MIT
"""Explicit, single-peer iAP2 transport experiment, not a CarPlay receiver."""
import esphome.codegen as cg
import esphome.config_validation as cv
import esphome.final_validate as fv
from esphome.components import esp32
from esphome.const import CONF_ID
from esphome.core import CORE
from ..portall_bt import PortallBT

DEPENDENCIES = ["portall_bt"]
CODEOWNERS = ["@youkorr"]
CONF_VIDEO_TEST = "video_test"
CONF_PORTALL_BT_ID = "portall_bt_id"
ns = cg.esphome_ns.namespace("portall_carplay")
PortallCarPlay = ns.class_("PortallCarPlay", cg.Component)
CONFIG_SCHEMA = cv.Schema({
    cv.GenerateID(): cv.declare_id(PortallCarPlay),
    cv.Optional(CONF_VIDEO_TEST, default=False): cv.boolean,
    cv.GenerateID(CONF_PORTALL_BT_ID): cv.use_id(PortallBT),
}).extend(cv.COMPONENT_SCHEMA)


def final_validate(config):
    parent = fv.full_config.get().get("portall_bt") or {}
    if str(parent.get("host_stack")) != "bluedroid":
        raise cv.Invalid("portall_carplay requires portall_bt host_stack: bluedroid")
    if config[CONF_VIDEO_TEST]:
        panel = fv.full_config.get().get("portall") or {}
        if (
            panel.get("width") != 800 or panel.get("height") != 1280
            or not panel.get("panel_buffers") or panel.get("usb", True)
            or "touchscreen_id" not in panel or "port" not in panel
        ):
            raise cv.Invalid(
                "video_test needs the Guition Portall 800x1280 profile with "
                "panel_buffers: true, usb: false, port and touchscreen_id"
            )
    return config


FINAL_VALIDATE_SCHEMA = final_validate


async def to_code(config):
    var = cg.new_Pvariable(config[CONF_ID])
    await cg.register_component(var, config)
    cg.add(var.set_parent(await cg.get_variable(config[CONF_PORTALL_BT_ID])))
    cg.add_define("USE_PORTALL_CARPLAY_WIRE")
    esp32.add_idf_sdkconfig_option("CONFIG_BT_SPP_ENABLED", True)
    esp32.add_idf_sdkconfig_option("CONFIG_BT_SDP_COMMON_ENABLED", True)
    if config[CONF_VIDEO_TEST]:
        cg.add_define("USE_PORTALL_VIDEO_TEST")
        cg.add(var.set_panel(await cg.get_variable(CORE.config["portall"][CONF_ID])))
        esp32.add_idf_component(name="espressif/esp_h264", ref="1.5.2")
        esp32.add_idf_sdkconfig_option("CONFIG_ESP_H264_DECODER_IRAM", False)
