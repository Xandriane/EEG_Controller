# I used AI to help write this, but the planning was my own.

"""The Emotions library (pip package pyem-st-artifacts): attention and relaxation estimates from the raw signal."""

try:
    from em_st_artifacts.emotional_math import EmotionalMath
    from em_st_artifacts.utils.lib_settings import MathLibSetting, ArtifactDetectSetting, MentalAndSpectralSetting
    from em_st_artifacts.utils.support_classes import RawChannels
except ImportError:  # the signal still streams without it, and there are no attention or relaxation values
    EmotionalMath = None

# Scale applied only to the input of the Emotions library (not the EEG chart or the games).
# Chosen by testing on the live recording and the recordings in ML-pipeline/data; the library's artifact check
# flags signal depending on its size, and this gain makes it accept the signal at this headset. See notes.
LIBRARY_INPUT_GAIN = 3.0
CALIBRATION_SEC = 30    # length of the calibration: sit still, eyes open, think of nothing


def make_emotions(fs: int):
    """A fresh Emotions library for one signal session, set up as in the library's own sample. None if it isn't installed."""
    if EmotionalMath is None:
        return None
    library = EmotionalMath(
        MathLibSetting(sampling_rate=fs, process_win_freq=25, fft_window=1000, n_first_sec_skipped=4,
                       bipolar_mode=True, channels_number=4, channel_for_analysis=0),
        # spect_art_by_totalp: judge spectral artifacts by total power. Set together with LIBRARY_INPUT_GAIN
        ArtifactDetectSetting(hanning_win_spectrum=True, num_wins_for_quality_avg=125, spect_art_by_totalp=True),
        MentalAndSpectralSetting())
    library.set_calibration_length(CALIBRATION_SEC)
    library.set_mental_estimation_mode(False)
    library.set_skip_wins_after_artifact(10)
    library.set_zero_spect_waves(True, 0, 1, 1, 1, 0)
    library.set_spect_normalization_by_bands_width(True)
    return library


def feed_emotions(library, pairs):
    """Pushes (left, right) bipolar pairs in volts into the Emotions library and processes them."""
    library.push_bipolars([RawChannels(left * LIBRARY_INPUT_GAIN, right * LIBRARY_INPUT_GAIN) for left, right in pairs])
    library.process_data_arr()


def read_mental_state(library):
    """The newest attention and relaxation estimates, with the calibration progress. None until the library has output."""
    estimates = library.read_mental_data_arr()
    if not estimates:
        return None
    latest = estimates[-1]
    bands = None
    shares = library.read_spectral_data_percents_arr()
    if shares:
        # each band's share of the total power. The library gives fractions that add up to 1, so scale to percent
        last = shares[-1]
        bands = {"delta": last.delta * 100, "theta": last.theta * 100, "alpha": last.alpha * 100,
                 "beta": last.beta * 100, "gamma": last.gamma * 100}
    return {
        "attention": latest.inst_attention,          # instant, percent
        "relaxation": latest.inst_relaxation,        # instant, percent
        "attentionRel": latest.rel_attention,        # relative to the calibration, percent
        "relaxationRel": latest.rel_relaxation,      # relative to the calibration, percent
        "calibrated": library.calibration_finished(),
        "calibrationPercent": library.get_calibration_percents(),
        "artifact": library.is_both_sides_artifacted(),
        "bands": bands,
    }
