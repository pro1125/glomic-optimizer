"""macOS versions of the optimizer actions (same keys and review flow as Windows)."""
from . import macos, permissions, power
from .optimizer import Action
from .results import ActionError, result


class MacPowerAction(Action):
    """The mac stand-in for 'Switch power plan': Low Power Mode on/off via pmset (needs the password prompt)."""
    key = "power_plan"
    meta = {"title": "Low Power Mode",
            "what": "Turns macOS Low Power Mode on or off for all power sources (pmset).",
            "why": "Low Power Mode lowers CPU/GPU performance to save energy. Turning it off can reduce stutter in games, mostly on laptops.",
            "risks": "More power draw, heat and fan noise; faster battery drain. Gains depend on your Mac and game.",
            "effect": "CPU/GPU performance headroom (not a guaranteed FPS gain)", "restart": False, "undo": True,
            "admin": "yes", "elevatable": True}
    # Windows plan names map onto the one switch macOS has.
    WANT_LOW_POWER = {"balanced": False, "high_performance": False, "ultimate": False, "power_saver": True}

    @staticmethod
    def _label(on):
        return "on" if on else "off"

    def _target(self, params):
        t = params.get("target")
        if t not in self.WANT_LOW_POWER:
            raise ActionError("failed", "Unknown power target.")
        if not permissions.is_mac():
            raise ActionError("unsupported", "Low Power Mode is only available on macOS.")
        return self.WANT_LOW_POWER[t]

    def _state(self):
        st = macos.power_state()
        if not st["supported"]:
            raise ActionError("unsupported", "This Mac does not offer Low Power Mode control (it is only available on supported laptops and some desktops).")
        return st["low_power"]

    def preview(self, params):
        try:
            want = self._target(params)
            cur = self._state()
        except ActionError as e:
            return result(e.status, str(e))
        noop = cur == want
        return result("success", "Already set; nothing to change." if noop else
                      ("Ready. macOS will ask for your password." if not permissions.is_admin() else "Ready."),
                      noop=noop, target=f"Low Power Mode: {self._label(cur)} -> {self._label(want)}",
                      before={"low_power": cur}, planned={"low_power": want}, needs_admin=True)

    def _set(self, enabled, elevate):
        r = macos.run_template("lowpower_set", elevate=elevate, is_admin=permissions.is_admin(), enabled=enabled)
        if r.returncode == macos.UAC_CANCELLED:
            raise ActionError("cancelled", "Permission was not granted (the macOS password prompt was declined). Nothing was changed.")
        if r.error == "needs_admin":
            raise ActionError("needs_admin", "Changing Low Power Mode needs your password. Use \u201cGrant permission\u201d.")
        if r.timed_out:
            raise ActionError("cancelled", "The macOS password prompt timed out. Nothing was changed.")
        if not r.ok:
            raise ActionError("failed", "macOS rejected the change.", error=(r.stderr or r.error)[:200])

    def apply(self, params, elevate=False):
        want = self._target(params)
        before = self._state()
        if not permissions.is_admin() and not elevate:
            raise ActionError("needs_admin", "Changing Low Power Mode needs your password. Use \u201cGrant permission\u201d.")
        self._set(want, elevate)
        now = macos.power_state()["low_power"]  # independent readback
        if now != want:
            try:
                self._set(before, elevate)
            except ActionError:
                pass
            raise ActionError("failed", "Verification failed: macOS did not keep the new setting. The previous setting was restored.")
        return {"target": f"Low Power Mode {self._label(want)}", "before": {"low_power": before}, "after": {"low_power": now},
                "summary": [f"Low Power Mode: {self._label(before)} \u2192 {self._label(now)}"]}

    def rollback(self, change, elevate=False):
        cur = macos.power_state()["low_power"]
        if cur != change["after"]["low_power"]:
            raise ActionError("unsupported", "Low Power Mode was changed by something else since; not touching it.", rollback_status="not_owned")
        if not permissions.is_admin() and not elevate:
            raise ActionError("needs_admin", "Restoring Low Power Mode needs your password.")
        self._set(change["before"]["low_power"], elevate)
        if macos.power_state()["low_power"] != change["before"]["low_power"]:
            raise ActionError("failed", "Could not verify the restored setting.")
        return {"after_rollback": {"low_power": change["before"]["low_power"]}}
