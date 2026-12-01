"""Services for the EZVIZ integration."""

from homeassistant.components.camera import DOMAIN as CAMERA_DOMAIN
from homeassistant.core import HomeAssistant, SupportsResponse, callback
from homeassistant.helpers import config_validation as cv, service
import voluptuous as vol

from .const import DOMAIN, SERVICE_SAVE_CLIP, SERVICE_WAKE_DEVICE


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Set up the services for the EZVIZ integration."""

    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        SERVICE_WAKE_DEVICE,
        entity_domain=CAMERA_DOMAIN,
        schema=None,
        func="perform_wake_device",
    )
    service.async_register_platform_entity_service(
        hass,
        DOMAIN,
        SERVICE_SAVE_CLIP,
        entity_domain=CAMERA_DOMAIN,
        schema={
            vol.Required("filename"): cv.string,
            vol.Optional("since"): cv.datetime,
            vol.Optional("wait", default=60): vol.All(
                vol.Coerce(float), vol.Range(min=0, max=300)
            ),
        },
        func="async_save_clip",
        supports_response=SupportsResponse.ONLY,
    )
