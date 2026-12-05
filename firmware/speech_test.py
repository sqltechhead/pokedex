"""Speaker test: plays a few narration clips from the SD card, nothing else.

From the serial console: import speech_test

The screen is switched off and the app isn't running, so nothing else uses
the CPU, the RAM or the SPI buses: the WAVs go straight from the card to the
amplifier (no mixer). Clean speech here but crackle in the app points at the
app; crackle here points at the wiring or the power supply.
"""

import gc
import time

import audiobusio
import audiocore
import busio
import displayio
import pins
import sdcardio
import storage

CLIPS = (1, 4, 7, 25)  # Bulbasaur, Charmander, Squirtle, Pikachu

displayio.release_displays()
spi = busio.SPI(pins.SD_SCK, MOSI=pins.SD_MOSI, MISO=pins.SD_MISO)
storage.mount(storage.VfsFat(sdcardio.SDCard(spi, pins.SD_CS, baudrate=pins.SD_BAUD)), "/sd")
i2s = audiobusio.I2SOut(pins.I2S_BCLK, pins.I2S_WS, pins.I2S_DATA)
buffer = bytearray(1024)  # WaveFile allows 8-1024 bytes on CircuitPython 10
gc.collect()
print("Free RAM:", gc.mem_free())
for number in CLIPS:
    path = f"/sd/pokedex/say/{number:04d}.wav"
    with open(path, "rb") as f:
        wav = audiocore.WaveFile(f, buffer)
        print("Playing", path, wav.sample_rate, "Hz")
        start = time.monotonic()
        i2s.play(wav)
        while i2s.playing:
            time.sleep(0.05)
        print("  finished in", round(time.monotonic() - start, 1), "s")
    time.sleep(1)
i2s.deinit()
print("Done. Press CTRL-D to restart the Pokedex.")
