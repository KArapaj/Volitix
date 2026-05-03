def preprocess_video(video_path: str, output_path: str, ml_manager) -> dict:
    """
    Compatibility stub for the old preprocessing hook.

    The worker now always processes the original uploaded video, so this
    function intentionally does not re-encode, crop, or trim anything. It
    returns a report shape that keeps downstream logging and database writes
    working without changing the source media.
    """
    report: dict = {
        "preprocessed":        False,
        "fps_normalized":      False,
        "brightness_corrected": False,
        "brightness_issue":    None,
        "court_cropped":       False,
        "court_bbox":          None,
        "original_fps":        None,
        "original_resolution": None,
        "mean_brightness":     None,
        "filters_applied":     [],
        "error":               None,
    }
    return report