class ReplaySource:
    """Serves one recorded scenario's windows, up to the current one, as if the canary were live."""

    def __init__(self, scenario, current_window=0):
        self.windows = {w["window"]: w for w in scenario["windows"]}
        self.current_window = current_window

    def rollout_status(self):
        current = self.windows[self.current_window]
        return {
            "current_window": self.current_window,
            "canary_weight": current["weight"],
            "total_windows": len(self.windows),
        }

    def window_metrics(self, window):
        if window > self.current_window:
            raise ValueError(f"window {window} is in the future (current window is {self.current_window})")
        if window not in self.windows:
            raise ValueError(f"no window {window} in this rollout")
        return self.windows[window]