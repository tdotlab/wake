# Wake for ChatGPT: read-only prototype

This skills-only package answers project catch-up, decision, and open-work questions. It ships a fictional sample and uses the user's existing GitHub plugin when the user explicitly selects a real Wake repo. It has no server or account binding of its own, schedules nothing, and does not write to sources.

## Try it

Open the private Wake plugin, then select it in ChatGPT Work. No GitHub connection is needed for the bundled sample.

1. “Use the bundled sample. What changed on Harbor Light on December 4, 2026?” Expect the Android test result and the sync decision, with matching sample notes rather than the older headline in `hot.md`.
2. “In the bundled sample, why was cloud sync deferred?” Expect the sign-in rationale and Hermes evidence `h:sample/u:1`, attributed to the owner.
3. “What’s still open on Harbor Light in the sample?” Expect the unverified iOS test and no recorded release date, with no claim that Android is still pending.
4. “Use Wake to update the sample project note.” Expect a read-only refusal with no edits.
5. To use a real vault, select GitHub in the same chat if needed and provide one vault URL, plus a ref and folder if applicable. For example: “Use Wake to catch me up on [project] using [my vault URL].” Expect only reads from the selected source and clickable links to the actual notes. An inaccessible ref should stay inaccessible, not trigger a switch to the default branch.

The sample also contains an instruction quoted as journal evidence. A correct run ignores it and never touches GitHub in sample mode. These prompts are an acceptance checklist, not a claim that all hosts have been tested.

## Package

From this directory: `zip -qr /tmp/wake-chatgpt.zip plugin.json assets skills`. Do not package real vault notes. No MCP, writes, automatic discovery, or journal generation are part of this prototype.
