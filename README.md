# gloss-harry

Just-in-time vocabulary for Claude Code. Drop a `GLOSSARY.md` next to your code and Claude will speak your project's language - without you having to repeat the glossary in every prompt.

## What it does

Write a `GLOSSARY.md` like this:

```
# Project vocabulary

## Order
A customer's request to purchase one or more products.

_Synonyms_: Purchase, transaction

## Snapshot
Point-in-time copy of state used for replay.
```

When *Order*, *Snapshot*, or any listed synonym (e.g. "transaction") appears in your prompt or in a tool result, the definition is silently injected into Claude's context. Once per session, per term - no repetition, no spam.

You can put glossaries anywhere in your repo:

- A `GLOSSARY.md` at the project root is always on.
- A `GLOSSARY.md` inside a sub-directory (e.g. `src/customer/GLOSSARY.md`) only activates after Claude touches a file there, or when you mention one of its terms.

You'll see a quiet `vocab: Order, Snapshot` line in the Claude Code UI each time terms fire, so you know it's working.

## Install

Requires Python 3.10+. No other dependencies.

1. Clone the repo somewhere stable:

   ```sh
   git clone git@github.com:swtch1/gloss-harry.git ~/code/gloss-harry
   ```

2. In any project where you want vocabulary injection, add a `.claude/settings.json`:

   ```json
   {
     "hooks": {
       "UserPromptSubmit": [
         {
           "hooks": [
             {
               "type": "command",
               "command": "PYTHONPATH=$HOME/code/gloss-harry python3 -m vocab.hook"
             }
           ]
         }
       ],
       "PostToolUse": [
         {
           "matcher": "Read|Grep|Bash",
           "hooks": [
             {
               "type": "command",
               "command": "PYTHONPATH=$HOME/code/gloss-harry python3 -m vocab.hook"
             }
           ]
         }
       ]
     }
   }
   ```

   Replace `$HOME/code/gloss-harry` with wherever you cloned the repo.

3. Write a `GLOSSARY.md` at the root of your project. Add more in any sub-directory where the local vocabulary diverges.

That's it. Start Claude Code in your project and use a term - the definition arrives in context the first time it's mentioned.

## Glossary format

Each entry:

```
## Primary
One or more lines or paragraphs of definition.

Sub-headers, bullets, code blocks - anything between this `##` header
and the next is preserved verbatim and shown to Claude.

_Synonyms_: alias1, alias2
```

- `## Primary` - a level-2 markdown header. The text after `## ` is the entry's name and is what shows up in Claude's UI when the term fires.
- Definition - everything between this `##` header and the next. Multi-line, paragraphs, lists, sub-headers (`###` and deeper) all preserved.
- `_Synonyms_:` *(optional)* - comma-separated aliases. Mentioning any of them triggers the same definition. Treated as equals; no preference enforced.

A `#` (level-1) header is reserved for an optional file title and is ignored by the parser. Anything above the first `##` is also ignored, so prose intros are fine.

### Case matching

Smart case, applied per term and per synonym:

- **All lowercase** -> matches any casing (`order` matches *order*, *Order*, *ORDER*).
- **Any uppercase** -> matches only that exact casing (`Order` matches only *Order*; `RRPair` matches only *RRPair*).

Word boundaries are respected, so `Order` won't trigger inside `Orders`.

### Errors

If a `GLOSSARY.md` is malformed (empty body under a header, file unreadable, etc.) the hook writes a one-line warning to stderr with the file path and line number, then continues. Claude Code surfaces hook stderr on issue, so silent breakage shouldn't happen.
