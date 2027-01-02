"""nidaqmx.system, as much of it as Newt uses: one device, Dev1."""


class _Device:
    name, product_type = "Dev1", "USB-6003"


class _Devices(list):
    @property
    def device_names(self):
        return [d.name for d in self]


class System:
    devices = _Devices([_Device()])

    @staticmethod
    def local():
        return System()
