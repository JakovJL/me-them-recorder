# Confluence article automation playbook

Use this playbook whenever an agent prepares or updates a Confluence article
for Me/Them Recorder. It separates content approval, draft editing, and final
publication so that browser automation cannot publish unapproved material.

## Non-negotiable boundary

- First prepare the complete proposed article in chat.
- Do not change Confluence until the user explicitly approves moving that text.
- An approval such as `переноси` authorizes editing the Confluence draft only.
- Never click **Update**, **Publish**, or an equivalent submission control unless
  the user explicitly authorizes publication in a separate instruction.
- Leave the final draft open for the user when they intend to submit it.

## Workflow

### 1. Inspect without editing

1. Read the existing Confluence page.
2. Inventory the supplied screenshots and record their exact paths.
3. Read the current product sources needed to verify claims. At minimum, verify
   the release number from `config.APP_VERSION` and reconcile user-facing facts
   with `README.md` and the relevant technical documentation.
4. Identify stale text, missing capabilities, unsupported claims, broken links,
   and screenshots that no longer match the product.
5. Do not type into the Confluence editor during this phase.

### 2. Prepare the article in chat

Provide both of the following before requesting approval:

1. A short update plan: what will change, what will remain, and where each
   screenshot will appear.
2. The complete replacement article, including its page title, headings,
   captions, links, limitations, and call to action.

Use this editorial method:

- Start with the reader's problem and the outcome the product enables.
- Explain the normal user journey before configuration details.
- Prefer specific, verifiable statements over marketing superlatives.
- Distinguish current behavior, optional functionality, limitations, and future
  plans. Never describe a possible or asynchronous result as immediate or
  guaranteed.
- Keep setup instructions close to the feature that requires them.
- End with installation/download information, known limitations, and support.
- Preserve terminology used by the current UI.

Revise the text in chat until the user explicitly approves it. Approval to
continue is not approval to publish.

### 3. Prepare browser and screenshots

Before editing:

- Use one signed-in Chrome or Edge profile and one Confluence edit tab.
- Enable the ChatGPT browser extension's **Allow access to file URLs** setting
  before starting a task that uploads local files. If the setting changes,
  start a fresh browser task before continuing.
- Ask the user not to interact with the controlled tab during the edit.
- Inspect every screenshot for API keys, access tokens, passwords, personal
  data, private URLs, or unrelated windows. Stop before uploading if redaction
  or user confirmation is required.
- Build an explicit screenshot map before editing:

| Marker | File | Article location | Caption |
|---|---|---|---|
| `[[SCREENSHOT: unique name]]` | Absolute file path | Target section | Final caption |

Inline screenshots are the default. Put a screenshot directly after the step
or result it explains. Use a gallery at the bottom only when the images are an
appendix, a comparison set, or otherwise not needed to follow the instructions.

### 4. Edit the draft

1. Set the approved page title and article text.
2. Insert a unique marker for every planned screenshot.
3. Confirm that the complete approved text is present before inserting images.
4. Let Confluence autosave the text.
5. Insert screenshots one at a time, or in small checked batches.

For Confluence, prefer image paste through the browser clipboard when the
hidden file chooser is unreliable. For every image:

1. Locate the exact marker.
2. Copy the intended image to the browser clipboard.
3. Paste it at the marker's paragraph.
4. Wait for the Confluence media block to appear.
5. Verify the image visually and verify that the media-block count increased.
6. Only then remove or replace the marker.
7. Wait for autosave before continuing after every few images.

Never delete a marker before successful insertion. Never replace the entire
article body after images have been inserted, because that can remove the media
nodes while leaving orphaned attachments.

### 5. Recover safely from failures

- If a file chooser times out, keep the marker and switch to clipboard paste.
- If focus moves to the wrong paragraph, stop and inspect the visible editor
  state before sending more keystrokes.
- If browser control disconnects, do not repeatedly reclaim the same tab. First
  preserve the autosaved draft, then start a fresh browser task or open the same
  edit URL in one new tab and verify the recovered content before continuing.
- Do not reload a tab while Confluence shows unsaved changes.
- Do not repeat a failed destructive step. Re-establish the exact marker,
  screenshot, and current media count first.
- If the user takes control of the tab, pause automation and re-read the current
  page state before resuming.

### 6. Verify and hand off

Complete every check before declaring the draft ready:

- [ ] Page title matches the approved title.
- [ ] The approved opening and all required sections are present.
- [ ] Product version and factual claims match current project sources.
- [ ] Old rejected wording is absent.
- [ ] All required links have the intended targets.
- [ ] Every screenshot is in the mapped section and has the intended caption.
- [ ] The number of Confluence media blocks matches the screenshot map.
- [ ] No `[[SCREENSHOT: ...]]` markers remain.
- [ ] No secrets or unintended personal data are visible.
- [ ] Confluence shows **Saved** / **Сохранено**.
- [ ] **Update** / **Publish** was not clicked.
- [ ] The edit tab is left open for user review and submission.

Report the result precisely: title, screenshot count, autosave status, checks
performed, and confirmation that publication was not submitted.

## Recommended task prompt

```text
Read the existing Confluence page and the supplied screenshots. First give me
an update plan and the complete proposed article here in chat. Do not edit
Confluence until I explicitly say "переноси". After that command, update only
the autosaved draft, place screenshots inline beside the relevant steps, verify
the final draft, and do not click Update or Publish.
```
