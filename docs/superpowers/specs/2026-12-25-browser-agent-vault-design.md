# Browser agent vault

Date: 2026-12-25
Status: approved

## Goal

A browser agent (a `browser_session` credential) stops at every field it has no value for and asks its
user. The vault gives it those values: a key, a value and a description, saved with the agent. When a
page has a field to fill in, the model looks in the vault first. When the vault has nothing that fits,
the browser asks the user as before.

## Decisions

- **The vault belongs to the browser agent.** It is a section of the agent's credential form, where its
  entries are created, changed and deleted. A browser task without an agent has no vault: it opens the
  site and asks before it acts, as today.
- **Private first.** Only the owner's runs use an entry. The switch "People I share this agent with can
  use it" opens one entry to those people's runs. Sharing the credential itself stays where it is, so
  there are no new share tables. Nobody but the owner lists or changes entries.
- **The value is written once.** No response carries it, also not the one that saves it. The list has
  the key, the description, the website and the switch.
- **A blank value deletes nothing.** On `PUT`, a value that is missing, `null`, empty or only spaces
  keeps the saved one. Deleting is a separate action. A new entry needs a value.
- **A website is a base address.** `linkedin.com` covers `https://www.linkedin.com`, its other
  subdomains and every page on them, such as `/login`. Whatever is entered is reduced to that:
  `https://www.linkedin.com/login` is saved as `linkedin.com`. The form is one text field that starts
  with the agent's own website; `*` stands for every website.
- **Code decides where a value goes, not the model.** A page can steer the model.
- No release tour entry.

## Storage

Table `browser_vault_entries` (migration 180): `id`, `credential_id` (deleted with the credential),
`key` (unique per agent), `description`, `encrypted_value`, `site`, `shared`, timestamps.

`encrypted_value` is Fernet under `ENCRYPTION_KEY`, one token per entry. It is not part of the
credential's `encrypted_config`: that is rewritten with the cookies after every run, and an entry can be
changed while the browser is at work.

The key rotation counts and rewrites these tokens like the others (`key_rotation.py`), so it does not
report "completed" while a value still needs the old key. An entry no configured key reads is listed as
unreadable, and its owner enters the value again.

## API

Owner only; anyone else gets 404. A credential from a Kubernetes Secret answers 409.

| Request | Does |
| --- | --- |
| `GET /api/credentials/{id}/vault` | Lists the entries without values |
| `POST /api/credentials/{id}/vault` | Adds one |
| `PUT /api/credentials/{id}/vault/{entry_id}` | Changes one; a blank value keeps the saved one |
| `DELETE /api/credentials/{id}/vault/{entry_id}` | Deletes one |

Up to 100 entries an agent, 1,000 characters a value (what a field of the question form takes).

## A run

1. `browser_agent()` loads the entries the user may use, still encrypted.
2. The model in the browser gets keys and descriptions and the tool
   `use_vault(fields=[{ref, key}], button)`. The first `ask_user` for fields is answered once with a
   reminder when the vault still has entries for this website.
3. The driver describes the fields, with the address of the frame they are in. Heym compares it with the
   entry's website. `http` pages get a value only where the agent's own address is `http` too.
4. The values are decrypted, hidden from every later answer of the driver (`session.hide`) and typed. The
   live picture shows dots, also for a value that is no password.
5. The button is pressed at once when the form is a sign-in: one password with at most one other field, or
   a single code or user name field, and a button that does not register, buy or delete. Every other form
   waits for the approval it needs today, with the vault's fields named and not shown.
6. A password, code or payment value is entered once a run. If the site refuses it, the browser asks, so
   that a wrong password does not lock the account.

A website that does not match, a missing key and an unreadable value all lead to `ask_user`, or, in
clients that cannot show a question, to the ending they have today.

The chat model sees the keys and descriptions too, so it does not ask in the chat for what the vault has.

## Where values never appear

Model requests, steps, events, traces, audit lines, exception messages, API responses. The audit log
names the key: `credential.vault_entry_create`, `_update`, `_delete`, and `credential.vault_use` with the
website.

## Tests

- `test_advisory_browser_vault.py`: responses without values, owner only, sharing, website rule, blank
  values, and a run against a real Chromium in which the value reaches the page and nothing else.
- `test_chat_browser_agent.py`: the loop. `test_key_rotation_postgres.py`: the rotation.
- Vitest for the form section, Playwright for create, edit with a blank value and delete.

## Not included

Values for browser tasks without an agent, one-time codes made from a seed, saving what the user typed
into the vault, and a vault screen in Heym Work. Work's chats use the vault, since they run in Heym.
