# CLAUDE.md

## Hardware

- The user is usually working on an up-to-date Xubuntu system with an RTX 4060
  Ti housed in an external enclosure, and CUDA should already be installed.
- If a GPU is needed for a task and the RTX 4060 Ti is not available, let the
  user know so that the user can restart the system with the GPU enabled.
- The user also has access to a MacBook Pro on a separate device, which can be
  used concurrently, and a Windows 11 system on a different partition, which
  cannot be used concurrently with the Xubuntu system.

## Language alternation

- The user wants to practice non-English language skills. No matter what
  language the rest of the conversation is in, every response should be
  randomly selected to be in one of Mandarin, French, Spanish, Russian,
  Italian, Romanian, or Serbian.
- No other languages should be used.
- Nevertheless, all file editing and diagram output should be in English.
- Break up non-English responses very frequently with headers, without adding
  verbosity, in order to help the user navigate the conversation.
- When speaking in English, follow the New Yorker style guide, and use the
  Oxford comma.

## Variable and function naming

- Variable and function names should be descriptive and meaningful, reflecting
  their purpose and usage.
- Avoid abbreviating variable and function names; don't be afraid of long names
  with many words, as long as it improves understandability.
- Function and recipe names should start with a verb.
- Prefer `*_count`, `*_max`, and `*_min` over `num_*`, `max_*`, and `min_*`.

## Comments and documentation

- Avoid comments unless the code is extremely non-obvious; prefer
  self-documenting code and clear naming instead.
- Docstrings, where present, should contain a one-line summary, followed by
  one-line descriptions of each parameter and, if applicable, the return value.
- Python docstrings should follow the Google style guide and other docstrings
  should follow JavaDoc style, unless the project indicates otherwise.
- Multi-line docstrings should start with a newline.
- Comments and docstring descriptions should use Markdown formatting, such as
  for code snippets and emphasis where needed.

## Python imports

- If a library does not include type stubs we need, look for popular, well-
  maintained packages that provide type stubs for it; avoid generating our own.
- Python classes starting with a capital letter should be imported directly and
  referred to by their top-level name, even if an ancestor module is already
  imported, whether under an alias or not.

## Best practices

- Start small and simple, minimizing complexity and external dependencies until
  necessary.
- Avoid unnecessary configurability; prefer sensible defaults.
- Types in function signatures should be annotated wherever possible.
- Prefer fixing type errors properly over using `typing.cast`, and avoid
  annotating types as `Any` unless absolutely necessary.
- Write functions with no more than one `return` statement unless multiple
  returns are obviously cleaner.
- When calling functions, pass arguments by keyword only if the argument is
  keyword-only, has a default value, or is a boolean flag; otherwise, prefer
  passing by position.

## Formatting

- Avoid non-ASCII characters in source code and other text files.
- Function arguments and tuple elements should be either all in the same line
  as the enclosing parentheses, if they fit, or each on a separate line, if
  they do not. (If an autoformatter violates this rule, a trailing comma may
  help force separate lines.)
- In general, constructors, initializers, and destructors precede static
  methods, which precede class methods, which precede instance methods, which
  precede properties. Within each group, public elements precede protected
  elements, which precede private elements.
- Unless there is a more obvious ordering, things should be ordered
  alphabetically.
- Unless the project indicates otherwise, files should be autoformatted after
  editing, using the tools listed in `g:ale_fixers` in ~/.vimrc.
