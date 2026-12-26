"""A stand-in for the language model that plays a script, so agent tests need no key and never vary."""

import json

from fastapi import FastAPI, Response


def call(name: str, **args) -> dict:
    return {"name": name, "args": args}


class FakeModel:
    """Each script step is a string (a reply), a list of calls, or a function(request) returning either."""

    def __init__(self):
        self.app = FastAPI()
        self.app.post("/chat/completions")(self.answer)
        self.reset()

    def reset(self):
        self.script, self.requests, self.fail_with, self.cut_off = [], [], [], 0

    def last_result(self, request: dict) -> dict:
        return json.loads(request["messages"][-1]["content"])

    def answer(self, request: dict) -> Response:
        self.requests.append(request)
        if self.fail_with:
            return Response(status_code=self.fail_with.pop(0))
        step = self.script.pop(0)
        if callable(step):
            step = step(request)
        if isinstance(step, str):
            deltas = [{"content": word + " "} for word in step.split()]
        else:
            deltas = [
                {
                    "tool_calls": [
                        {
                            "index": i,
                            "id": f"c{len(self.requests)}_{i}",
                            "function": {"name": c["name"], "arguments": json.dumps(c["args"])},
                            "extra_content": {"google": {"thought_signature": f"sig{len(self.requests)}"}},
                        }
                    ]
                }
                for i, c in enumerate(step)
            ]
        chunks = [{"choices": [{"delta": d}]} for d in deltas]
        if self.cut_off:  # what Gemini did on the live site: the text just stops
            self.cut_off -= 1
            return Response(f"data: {json.dumps(chunks[0])}\n\n", media_type="text/event-stream")
        chunks.append({"choices": [{"delta": {}, "finish_reason": "stop"}]})
        chunks.append({"choices": [], "usage": {"prompt_tokens": 100, "completion_tokens": 10, "total_tokens": 115}})
        body = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"
        return Response(body, media_type="text/event-stream")
