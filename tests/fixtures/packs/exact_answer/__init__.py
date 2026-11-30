"""A second pack, for tests only: answer a question, no tools (decision 43).

It exists to put the brief's test to the code: can a task that is not tool use be run,
checked and recorded without changing the core? It is not the project's second pack; which
task that is remains the owner's choice. Nothing under src/ knows this package exists.
"""

from quollity.roles import Pack

PACK = Pack(name="exact-answer", version="1", summary="test only: the answer must contain the expected text",
            hooks_module="tests.fixtures.packs.exact_answer.hooks")
