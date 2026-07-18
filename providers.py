"""AI provider abstraction.

Which vendor/model the bot uses is entirely driven by config.yaml
(llm_provider, api_key_env, embedding_model, chat_model, embedding_dimensions).
Add a new vendor by writing a class with embed()/chat()/retryable_errors
and registering it in _PROVIDERS — no other file needs to change.
"""

import os

import config


class GeminiProvider:
    def __init__(self, api_key, embedding_model, chat_model, embedding_dimensions):
        from google import genai

        self.client = genai.Client(api_key=api_key)
        self.embedding_model = embedding_model
        self.chat_model = chat_model
        self.embedding_dimensions = embedding_dimensions

    def embed(self, text):
        response = self.client.models.embed_content(
            model=self.embedding_model,
            contents=text,
            config={"output_dimensionality": self.embedding_dimensions},
        )
        return response.embeddings[0].values

    def chat(self, prompt):
        response = self.client.models.generate_content(model=self.chat_model, contents=prompt)
        return response.text

    @property
    def retryable_errors(self):
        from google.genai import errors
        return (errors.ServerError,)


class OpenAIProvider:
    def __init__(self, api_key, embedding_model, chat_model, embedding_dimensions):
        from openai import OpenAI

        self.client = OpenAI(api_key=api_key)
        self.embedding_model = embedding_model
        self.chat_model = chat_model
        self.embedding_dimensions = embedding_dimensions

    def embed(self, text):
        response = self.client.embeddings.create(
            model=self.embedding_model,
            input=text,
            dimensions=self.embedding_dimensions,
        )
        return response.data[0].embedding

    def chat(self, prompt):
        response = self.client.chat.completions.create(
            model=self.chat_model,
            messages=[{"role": "user", "content": prompt}],
        )
        return response.choices[0].message.content

    @property
    def retryable_errors(self):
        import openai
        return (openai.InternalServerError, openai.APIConnectionError)


_PROVIDERS = {
    "gemini": GeminiProvider,
    "openai": OpenAIProvider,
}


def get_provider():
    name = config.get("llm_provider", "gemini")
    provider_cls = _PROVIDERS.get(name)
    if provider_cls is None:
        raise ValueError(
            f"Unknown llm_provider '{name}' in config.yaml. Supported: {list(_PROVIDERS)}"
        )

    api_key_env = config.get("api_key_env")
    api_key = os.getenv(api_key_env)
    if not api_key:
        raise RuntimeError(
            f"config.yaml sets api_key_env: {api_key_env}, but that variable "
            f"is not set in .env (or the environment)."
        )

    return provider_cls(
        api_key=api_key,
        embedding_model=config.get("embedding_model"),
        chat_model=config.get("chat_model"),
        embedding_dimensions=config.get("embedding_dimensions"),
    )
