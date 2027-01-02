"""nidaqmx.stream_readers, as much of it as Newt uses."""


class AnalogMultiChannelReader:
    def __init__(self, in_stream):
        self._task = in_stream

    def read_many_sample(self, data, number_of_samples_per_channel=1, timeout=10.0):
        self._task._read_many(data, number_of_samples_per_channel, timeout)
        return number_of_samples_per_channel
