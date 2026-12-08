"""Step 0: prove AGENT_MODEL alone picks the model. Run once per model.

    uv run python tests/smoke_test.py

Not a pytest test: it calls a paid API, so it only runs when launched directly.
"""

import os
import sys

from dotenv import load_dotenv
from langchain.chat_models import init_chat_model

if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # Windows consoles choke on emoji replies
    load_dotenv()  # does not override AGENT_MODEL if it is set in the shell
    model_name = os.environ["AGENT_MODEL"]
    reply = init_chat_model(model_name).invoke("say hello")
    print(f"{model_name} -> {reply.text}")
    print("tokens:", reply.usage_metadata)  # quiz 3.2.4: compare cost per model
