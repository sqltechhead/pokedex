"""The main loop: buttons in, screen and sound out.

The screen only redraws after a button press, and the loop naps between
checks, which keeps the Pico's power draw low on battery.
"""

import gc
import time

from dex import hardware, state
from dex.audio import EntryAudio
from dex.browse import Browse
from dex.index import Dex
from dex.records import Records
from dex.screens import UI, Fonts
from dex.settings import Settings
from dex.timing import Repeater, ScreenSleep

DATA = hardware.SD_MOUNT + "/pokedex"
SETTINGS_FILE = hardware.SD_MOUNT + "/settings.json"
NAP = 0.01
"""Seconds between checks for button presses and the end of the cry."""
SPLASH_SECONDS = (1.5, 3.0)
"""The start-up screen stays at least this long, and at most this long while the
jingle (about 1.3 s) plays."""
BATTERY_EVERY = 30000
"""Milliseconds between battery readings."""


def now_ms():
    return time.monotonic_ns() // 1000000


class StartLog:
    """Prints how long each start-up step took, on the serial console only."""

    def __init__(self):
        self._last = now_ms()

    def step(self, label):
        now = now_ms()
        print("start-up:", label, now - self._last, "ms, free RAM", gc.mem_free())
        self._last = now


def run():
    log = StartLog()
    display = hardware.display()
    backlight = hardware.Backlight(display)
    records = Records(DATA)
    # Audio first: its DMA buffers need one contiguous block, which is gone
    # once the index, fonts and screens have broken up the heap
    # ("Unable to allocate buffers for signed conversion").
    audio = EntryAudio(hardware.audio_out(), records)
    log.step("screen and audio")
    fonts = Fonts()
    ui = UI(display, fonts, records)
    try:
        hardware.mount_sd()
        # The splash first, with only its own font: loading everything else
        # takes a while, and until the first refresh the screen shows noise.
        fonts.load(DATA + "/fonts", ("title",))
        log.step("SD card and splash font")
        settings = Settings.load(SETTINGS_FILE)
        ui.splash()
        backlight.set(True, settings.backlight)
        display.refresh()
        log.step("splash drawn")
        dex = Dex.load(DATA + "/index.tsv")
        log.step("index")
    except OSError:
        ui.message("NO SD CARD", "Put in the Pokedex SD card, then press RESET.")
        backlight.set(True)
        display.refresh()
        while True:
            time.sleep(1)

    fonts.load(DATA + "/fonts")
    log.step("fonts")
    st = state.PokedexState(dex, records.entry, settings, browse=Browse(DATA + "/cat", dex))
    log.step("browse and state")
    audio.apply(st.settings)
    keys = hardware.buttons()
    start_up(audio, keys)
    log.step("jingle")
    sleep = ScreenSleep(now_ms())
    repeater = Repeater()
    meter = hardware.Battery()
    next_reading = 0
    ui.show(st)
    log.step("list built")
    display.refresh()
    log.step("list drawn")

    while True:
        time.sleep(NAP)
        audio.poll()
        now = now_ms()
        actions = []
        event = keys.events.get()
        while event:
            action = hardware.BUTTON_ACTIONS[event.key_number]
            if event.released:
                repeater.release(action)
            elif sleep.note_input(now):
                # The press that wakes the screen does nothing else.
                backlight.set(True, st.settings.backlight)
            else:
                repeater.press(action, now, state.DPAD)
                actions.append(action)
            event = keys.events.get()
        held = repeater.due(now)
        if held is not None:
            actions.append(held)

        if now >= next_reading:
            next_reading = now + BATTERY_EVERY
            ui.battery.show(meter.volts())
            if not sleep.asleep and not actions:
                display.refresh()

        if actions:
            sleep.last_input = now
            sound = handle(actions, st, ui, audio)
            backlight.set(True, st.settings.backlight)
            display.refresh()
            # Only now: a full refresh takes about 340 ms on the Pico, and sound
            # started before it runs the audio buffer dry, which crackles.
            if sound is not None:
                audio.play_paths(sound)
        elif sleep.due(st.settings.sleep_minutes, now):
            sleep.asleep = True
            audio.stop()
            backlight.set(False)


def start_up(audio, keys):
    """Keep the splash (drawn before loading) up while the jingle plays; any button skips it."""
    audio.play_paths([DATA + "/sfx/startup.wav"])
    shortest, longest = SPLASH_SECONDS
    start = time.monotonic()
    while True:
        audio.poll()
        elapsed = time.monotonic() - start
        if keys.events.get() or elapsed > longest or (elapsed > shortest and not audio.busy):
            break
        time.sleep(NAP)
    audio.stop()
    keys.events.clear()


def handle(actions, st, ui, audio):
    """Apply the presses, save settings, stop audio if due and redraw.

    Returns the files to play once the screen has been refreshed, or None."""
    before = (st.view, st.selected_id)
    settings_before = st.settings
    for action in actions:
        st.handle(action)

    if st.settings != settings_before:
        audio.apply(st.settings)
        saved = st.settings.save(SETTINGS_FILE)
        ui.notice = "" if saved else "Couldn't save settings: is the SD card locked?"
    sound = None
    if st.quiz_sound:
        target = st.dex.ids[st.quiz.target]
        sfx = DATA + "/sfx/" + st.quiz_sound + ".wav"
        sound = [sfx, ui.records.existing("cry", target, "wav")]
        st.quiz_sound = None
    elif state.audio_due(before, st) or st.replay:
        st.replay = False
        sound = audio.entry_paths(st.selected_id)
    elif st.view != before[0] and before[0] in (state.DETAIL, state.QUIZ):
        audio.stop()  # leaving the entry or quiz ends its sound
    ui.show(st)
    return sound
