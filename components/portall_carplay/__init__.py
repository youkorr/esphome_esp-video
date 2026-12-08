# SPDX-License-Identifier: MIT
"""Explicit, single-peer iAP2 transport experiment, not a CarPlay receiver."""
import esphome.codegen as cg
import esphome.config_validation as cv
import esphome.final_validate as fv
from esphome.components import esp32
from esphome.const import CONF_ID
from ..portall_bt import PortallBT

DEPENDENCIES = ["portall_bt"]
CODEOWNERS = ["@youkorr"]
CONF_PORTALL_BT_ID = "portall_bt_id"
ns = cg.esphome_ns.namespace("portall_carplay")
PortallCarPlay = ns.class_("PortallCarPlay", cg.Component)
CONFIG_SCHEMA = cv.Schema({
    cv.GenerateID(): cv.declare_id(PortallCarPlay),
    cv.GenerateID(CONF_PORTALL_BT_ID): cv.use_id(PortallBT),
}).extend(cv.COMPONENT_SCHEMA)


def final_validate(config):
    parent = fv.full_config.get().get("portall_bt") or {}
    if str(parent.get("host_stack")) != "bluedroid":
        raise cv.Invalid("portall_carplay requires portall_bt host_stack: bluedroid")
    return config


FINAL_VALIDATE_SCHEMA = final_validate


async def to_code(config):
    var = cg.new_Pvariable(config[CONF_ID])
    await cg.register_component(var, config)
    cg.add(var.set_parent(await cg.get_variable(config[CONF_PORTALL_BT_ID])))
    cg.add_define("USE_PORTALL_CARPLAY_WIRE")
    esp32.add_idf_sdkconfig_option("CONFIG_BT_SPP_ENABLED", True)
    esp32.add_idf_sdkconfig_option("CONFIG_BT_SDP_COMMON_ENABLED", True)
