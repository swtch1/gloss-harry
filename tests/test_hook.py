import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from textwrap import dedent


REPO = Path(__file__).resolve().parents[1]


FIVE_TERM_GLOSSARY = dedent(
    """\
    ## Order
    A customer's request to purchase one or more products.

    _Synonyms_: Purchase, transaction

    ## RRPair
    Internal representation of a single recorded request/response.

    _Synonyms_: trace, exchange

    ## MaterializationCascade
    Chain of dependent recomputations triggered by a snapshot refresh.

    _Synonyms_: ripple, knock-on

    ## Snapshot
    Point-in-time copy of state used for replay.

    _Synonyms_: dump, image

    ## Cohort
    Group of users sharing a defining attribute used for analysis.

    _Synonyms_: bucket, segment
    """
)


def run_hook(payload: dict, cwd: Path) -> tuple[int, str, str]:
    """Invoke the hook entry point with payload on stdin."""
    proc = subprocess.run(
        [sys.executable, "-m", "vocab.hook"],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        cwd=str(REPO),
        env={**os.environ, "PYTHONPATH": str(REPO)},
        timeout=10,
    )
    return proc.returncode, proc.stdout, proc.stderr


class HookTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cwd = Path(self.tmp.name)
        (self.cwd / "GLOSSARY.md").write_text(FIVE_TERM_GLOSSARY)

    def _payload(self, prompt, session_id="sess-1", event="UserPromptSubmit"):
        return {
            "session_id": session_id,
            "cwd": str(self.cwd),
            "hook_event_name": event,
            "prompt": prompt,
        }

    def _parse_out(self, stdout):
        self.assertTrue(stdout.strip(), "hook produced no stdout")
        return json.loads(stdout)

    # --- I/O contract -----------------------------------------------------

    def test_silent_when_no_match(self):
        code, out, err = run_hook(self._payload("nothing relevant"), self.cwd)
        self.assertEqual(code, 0, msg=err)
        self.assertEqual(out.strip(), "")

    def test_user_prompt_submit_emits_additional_context(self):
        code, out, _ = run_hook(self._payload("Tell me about Order."), self.cwd)
        self.assertEqual(code, 0)
        doc = self._parse_out(out)
        spec = doc["hookSpecificOutput"]
        self.assertEqual(spec["hookEventName"], "UserPromptSubmit")
        self.assertIn("[vocabulary] Order", spec["additionalContext"])
        self.assertIn(
            "A customer's request to purchase one or more products.",
            spec["additionalContext"],
        )

    def test_payload_includes_synonyms_line(self):
        code, out, _ = run_hook(self._payload("Tell me about Order."), self.cwd)
        doc = self._parse_out(out)
        self.assertIn(
            "Synonyms: Purchase, transaction",
            doc["hookSpecificOutput"]["additionalContext"],
        )

    def test_post_tool_use_reads_tool_response(self):
        payload = {
            "session_id": "sess-tool",
            "cwd": str(self.cwd),
            "hook_event_name": "PostToolUse",
            "tool_name": "Read",
            "tool_input": {"file_path": "/x"},
            "tool_response": {"content": "Saw an RRPair in the file."},
        }
        code, out, _ = run_hook(payload, self.cwd)
        self.assertEqual(code, 0)
        doc = self._parse_out(out)
        spec = doc["hookSpecificOutput"]
        self.assertEqual(spec["hookEventName"], "PostToolUse")
        self.assertIn("[vocabulary] RRPair", spec["additionalContext"])

    def test_emits_system_message_with_injected_canonical_names(self):
        prompt = "Tell me about Order and the latest Snapshot."
        _, out, _ = run_hook(self._payload(prompt, session_id="sysmsg"), self.cwd)
        doc = self._parse_out(out)
        self.assertIn("systemMessage", doc)
        # Order and Snapshot, canonical names only, comma-separated.
        msg = doc["systemMessage"]
        self.assertTrue(msg.startswith("vocab:"), msg)
        self.assertIn("Order", msg)
        self.assertIn("Snapshot", msg)

    def test_synonym_triggers_canonical_definition(self):
        code, out, _ = run_hook(self._payload("That bucket of users"), self.cwd)
        doc = self._parse_out(out)
        self.assertIn("[vocabulary] Cohort", doc["hookSpecificOutput"]["additionalContext"])

    # --- Dedup / objective metric ----------------------------------------

    def test_objective_metric_three_then_zero(self):
        """First call: 3 terms injected (mix of primary + synonym).
        Second call same session: zero re-injected even though terms re-appear."""
        # Mentions Order (canonical), Snapshot (canonical), Cohort (via "segment" synonym).
        prompt = (
            "Yesterday's Order failed. "
            "Take a Snapshot and review the segment of users impacted."
        )

        code1, out1, _ = run_hook(self._payload(prompt, session_id="metric"), self.cwd)
        self.assertEqual(code1, 0)
        doc1 = self._parse_out(out1)
        ctx1 = doc1["hookSpecificOutput"]["additionalContext"]
        injected1 = {line.split()[1].rstrip(":") for line in ctx1.splitlines() if line.startswith("[vocabulary] ")}
        self.assertEqual(injected1, {"Order", "Snapshot", "Cohort"})

        # Second call, same session, same terms - must be silent.
        code2, out2, _ = run_hook(self._payload(prompt, session_id="metric"), self.cwd)
        self.assertEqual(code2, 0)
        self.assertEqual(out2.strip(), "", msg=f"expected silence on second mention, got: {out2!r}")

    def test_new_term_after_partial_dedup_still_emits(self):
        # First call hits Order.
        run_hook(self._payload("about Order", session_id="partial"), self.cwd)
        # Second call hits Order again (dedup'd) and Snapshot (new).
        code, out, _ = run_hook(
            self._payload("Order and Snapshot", session_id="partial"), self.cwd
        )
        self.assertEqual(code, 0)
        doc = self._parse_out(out)
        ctx = doc["hookSpecificOutput"]["additionalContext"]
        self.assertNotIn("[vocabulary] Order", ctx)
        self.assertIn("[vocabulary] Snapshot", ctx)

    def test_different_sessions_dont_share_state(self):
        run_hook(self._payload("Order here", session_id="A"), self.cwd)
        code, out, _ = run_hook(self._payload("Order here", session_id="B"), self.cwd)
        doc = self._parse_out(out)
        self.assertIn("[vocabulary] Order", doc["hookSpecificOutput"]["additionalContext"])

    def test_empty_stdin_does_not_crash(self):
        proc = subprocess.run(
            [sys.executable, "-m", "vocab.hook"],
            input="",
            capture_output=True,
            text=True,
            cwd=str(REPO),
            env={**os.environ, "PYTHONPATH": str(REPO)},
            timeout=10,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertEqual(proc.stdout.strip(), "")


SUB_GLOSSARY = dedent(
    """\
    ## Invoice
    A formal request for payment for delivered goods or services.

    _Synonyms_: bill, statement
    """
)


class ProgressiveExposureTests(unittest.TestCase):
    """Sub-directory GLOSSARY.md only contributes after the agent has touched
    a file in that directory. Root GLOSSARY.md is always-on."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cwd = Path(self.tmp.name).resolve()
        # Root: 5-term glossary (always-on).
        (self.cwd / "GLOSSARY.md").write_text(FIVE_TERM_GLOSSARY)
        # Sub: Invoice term, hidden until customer/ is touched.
        sub = self.cwd / "src" / "customer"
        sub.mkdir(parents=True)
        (sub / "GLOSSARY.md").write_text(SUB_GLOSSARY)
        # An actual code file we'll have the (mock) agent read.
        (sub / "checkout.go").write_text("package customer\n")

    def _user_prompt(self, prompt, session_id):
        return run_hook(
            {
                "session_id": session_id,
                "cwd": str(self.cwd),
                "hook_event_name": "UserPromptSubmit",
                "prompt": prompt,
            },
            self.cwd,
        )

    def _post_tool_use(self, session_id, tool_name, file_path, response_text=""):
        return run_hook(
            {
                "session_id": session_id,
                "cwd": str(self.cwd),
                "hook_event_name": "PostToolUse",
                "tool_name": tool_name,
                "tool_input": {"file_path": str(file_path)},
                "tool_response": response_text,
            },
            self.cwd,
        )

    def test_root_term_always_eligible(self):
        # Order is in root GLOSSARY.md - eligible without any activation.
        _, out, _ = self._user_prompt("Tell me about Order.", "fresh")
        self.assertIn("[vocabulary] Order", json.loads(out)["hookSpecificOutput"]["additionalContext"])

    def test_tool_response_mentioning_sub_term_silent_before_activation(self):
        # PostToolUse on Bash whose response surfaces "Invoice" - no
        # activation has happened, so the sub dir stays closed and the term
        # is not injected.
        _, out, _ = self._post_tool_use(
            "cold-tool",
            "Bash",
            Path("/irrelevant"),
            response_text="we generate an Invoice here",
        )
        self.assertEqual(out.strip(), "", msg=f"expected silence, got {out!r}")

    def test_read_activates_directory_then_tool_response_eligible(self):
        # Before activation: tool-response scan is silent.
        _, out1, _ = self._post_tool_use(
            "warm",
            "Bash",
            Path("/irrelevant"),
            response_text="generate an Invoice",
        )
        self.assertEqual(out1.strip(), "")
        # Agent reads a file in customer/ - PostToolUse activates the dir.
        self._post_tool_use(
            "warm", "Read", self.cwd / "src" / "customer" / "checkout.go"
        )
        # After: tool response with Invoice now emits.
        _, out2, _ = self._post_tool_use(
            "warm",
            "Bash",
            Path("/irrelevant"),
            response_text="generate an Invoice",
        )
        self.assertIn(
            "[vocabulary] Invoice",
            json.loads(out2)["hookSpecificOutput"]["additionalContext"],
        )

    def _tool_response_sees_invoice(self, session_id) -> bool:
        """True iff a Bash tool response with 'Invoice' triggers an injection.
        Lets us probe activation state without relying on a user prompt (which
        would self-activate via user-mention)."""
        _, out, _ = self._post_tool_use(
            session_id,
            "Bash",
            Path("/irrelevant"),
            response_text="we generate an Invoice",
        )
        return "[vocabulary] Invoice" in out

    def test_edit_alone_does_not_activate(self):
        # Edit can only happen after a prior Read of the same file (Claude
        # Code enforces this), so the Read is what activates. Bare Edit
        # without a prior Read must be a no-op for activation.
        self._post_tool_use(
            "edit-only", "Edit", self.cwd / "src" / "customer" / "checkout.go"
        )
        self.assertFalse(self._tool_response_sees_invoice("edit-only"))

    def test_write_alone_does_not_activate(self):
        # Scaffolding a file in a dir the agent has never read from is a
        # weak signal of engagement - leave the sub vocabulary inactive.
        self._post_tool_use(
            "write-only", "Write", self.cwd / "src" / "customer" / "new.go"
        )
        self.assertFalse(self._tool_response_sees_invoice("write-only"))

    def test_grep_does_not_activate(self):
        # Grep against a customer/ path is a search, not a focused touch.
        # By design only Read activates.
        self._post_tool_use(
            "grep-sess", "Grep", self.cwd / "src" / "customer" / "checkout.go"
        )
        self.assertFalse(self._tool_response_sees_invoice("grep-sess"))

    def test_read_outside_repo_does_not_activate(self):
        # File path outside cwd: activation walk bails out.
        self._post_tool_use("out-sess", "Read", Path("/etc/hosts"))
        self.assertFalse(self._tool_response_sees_invoice("out-sess"))

    def test_activation_persists_across_hook_invocations(self):
        # Activate, then make TWO subsequent prompts in the same session.
        self._post_tool_use(
            "persist", "Read", self.cwd / "src" / "customer" / "checkout.go"
        )
        # First post-activation prompt sees Invoice.
        _, out1, _ = self._user_prompt("Tell me about Invoice.", "persist")
        self.assertIn("Invoice", out1)
        # Dedup: second prompt is silent (same term).
        _, out2, _ = self._user_prompt("Tell me about Invoice.", "persist")
        self.assertEqual(out2.strip(), "")

    def test_user_prompt_mention_activates_sub_dir_and_emits(self):
        # First-time mention of a sub term: must activate AND emit in the
        # same hook call - the user shouldn't have to ask twice.
        _, out, _ = self._user_prompt("Tell me about Invoice.", "mention-1")
        doc = json.loads(out)
        self.assertIn(
            "[vocabulary] Invoice",
            doc["hookSpecificOutput"]["additionalContext"],
        )

    def test_user_prompt_mention_via_synonym_activates(self):
        _, out, _ = self._user_prompt("Send the bill please.", "syn-act")
        doc = json.loads(out)
        # bill is a synonym for Invoice -> Invoice's GLOSSARY.md activates.
        self.assertIn(
            "[vocabulary] Invoice",
            doc["hookSpecificOutput"]["additionalContext"],
        )

    def test_user_prompt_activation_persists_for_subsequent_tool_response(self):
        # User mentions Invoice; later, a tool response in the same session
        # also mentions Invoice. First call emits; second tool-response call
        # is silent (dedup), but the dir stays active so OTHER mentions in
        # that dir (if any) would now flow through.
        self._user_prompt("Tell me about Invoice.", "persist-2")
        # Tool response mentions Invoice again - dedup keeps it silent.
        _, out2, _ = self._post_tool_use(
            "persist-2",
            "Read",
            self.cwd / "src" / "customer" / "checkout.go",
            response_text="we generate an Invoice on completion",
        )
        self.assertEqual(out2.strip(), "")

    def test_post_tool_use_response_scan_uses_active_dirs(self):
        """Tool-response scan must respect activation: a Read whose response
        contains an Invoice mention should NOT emit if the file isn't under
        an activated dir."""
        # File outside customer/, response mentions Invoice.
        outside = self.cwd / "src" / "other.go"
        outside.parent.mkdir(parents=True, exist_ok=True)
        outside.write_text("x")
        _, out, _ = self._post_tool_use(
            "scope", "Read", outside, response_text="we generate an Invoice here"
        )
        # other.go is under src/, not src/customer/. No GLOSSARY.md at src/, so
        # activation_for_file returns empty -> Invoice still inactive -> silent.
        self.assertEqual(out.strip(), "")


if __name__ == "__main__":
    unittest.main()
