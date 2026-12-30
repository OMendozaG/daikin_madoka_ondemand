# GitHub Copilot instructions for daikin_madoka

Read the [maintenance guide](../docs/maintenance.md) for the Bluetooth Low
Energy (BLE) implementation and integration requirements.

- Follow the standard Home Assistant `custom_components/` layout for Python.
- Generate valid ESPHome YAML and use C++ lambdas where needed.
- Document BLE UUIDs and the meaning of individual bytes in code comments.
- Prefer dependencies already included in Home Assistant.
