"""
utils/llm/provider.py — LLMProvider 可插拔实现
=============================================================================
[新增] 2026-08-28 依据契约4（utils/search/llm_interface.py 的 LLMProvider 协议）
实现可插拔 LLM 后端。LLM 内核不硬编码 client，通过 provider 注入。

设计：
  - OpenAICompatibleProvider：OpenAI / DeepSeek / 任意 OpenAI 兼容端点，
    统一走 openai 包，只差 base_url + model。
  - CustomProvider：包装外部自定义调用函数 fn(messages) -> str，
    对应原 factor/v5/llm 的 custom_call 口子。
  - make_provider()：工厂，按 provider 名构造。

与 factor/v5/llm/generator.py 的关系：
  - 原 generator 在 __init__ 里硬编码 OpenAI/DeepSeek client 构造，
    违反契约4「provider 独立成类、可插拔」的设计。
  - 本模块把 client 构造收敛到 provider，generator 只消费 LLMProvider 协议。
"""

from typing import Callable, Dict, List, Optional

from utils.search.llm_interface import LLMProvider


class OpenAICompatibleProvider:
    """OpenAI 兼容 LLM 后端（OpenAI / DeepSeek / vLLM / Ollama 等）。

    Args:
        model: 模型名（如 'gpt-4o-mini' / 'deepseek-chat'）。
        api_key: API key。
        base_url: API 地址（默认按 provider 名给常见端点）。
        provider: 端点品牌名，仅用于默认 base_url 选择。
    """

    def __init__(self, model: str, api_key: Optional[str] = None,
                 base_url: Optional[str] = None,
                 provider: str = 'openai'):
        self.model = model
        self.api_key = api_key
        self.base_url = base_url or self._default_base_url(provider)
        self._client = None

    @staticmethod
    def _default_base_url(provider: str) -> Optional[str]:
        # [新增] 2026-08-28 仅给已知端点提供默认，未知端点由调用方显式传 base_url
        defaults = {
            'openai': 'https://api.openai.com/v1',
            'deepseek': 'https://api.deepseek.com/v1',
        }
        return defaults.get(provider)

    def _get_client(self):
        if self._client is None:
            try:
                from openai import OpenAI
            except ImportError as e:
                # [修复] 2026-08-28 延迟 import 时给出明确依赖提示，避免静默失败
                raise ImportError('需要 openai 包: pip install openai') from e
            kwargs = {'api_key': self.api_key}
            if self.base_url:
                kwargs['base_url'] = self.base_url
            self._client = OpenAI(**kwargs)
        return self._client

    def call(self, messages: List[Dict[str, str]],
             temperature: float = 0.8,
             max_tokens: int = 2000) -> str:
        """发起一次对话，返回文本回复（契约4 LLMProvider 协议）。"""
        client = self._get_client()
        resp = client.chat.completions.create(
            model=self.model,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        return resp.choices[0].message.content


class CustomProvider:
    """包装外部自定义调用函数的 provider。

    Args:
        custom_call: fn(messages) -> str，由调用方注入（本地模型/代理等）。
    """

    def __init__(self, custom_call: Callable[[List[Dict[str, str]]], str]):
        if custom_call is None:
            raise ValueError('CustomProvider 需要 custom_call 函数')
        self.custom_call = custom_call

    def call(self, messages: List[Dict[str, str]],
             temperature: float = 0.8,
             max_tokens: int = 2000) -> str:
        # [说明] 2026-08-28 自定义函数签名与原 custom_call 一致，忽略温度/长度
        return self.custom_call(messages)


def make_provider(provider: str = 'openai',
                  model: Optional[str] = None,
                  api_key: Optional[str] = None,
                  base_url: Optional[str] = None,
                  custom_call: Optional[Callable] = None) -> LLMProvider:
    """工厂：按 provider 名构造 LLMProvider 实现。

    Args:
        provider: 'openai' | 'deepseek' | 'custom'（或任意 OpenAI 兼容品牌名）。
        model: 模型名（缺省按品牌给默认）。
        api_key: API key。
        base_url: 自定义 API 地址（优先于品牌默认）。
        custom_call: provider='custom' 时必填。

    Returns:
        满足契约4 LLMProvider 协议的对象。
    """
    if provider == 'custom':
        return CustomProvider(custom_call)

    default_models = {
        'openai': 'gpt-4o-mini',
        'deepseek': 'deepseek-chat',
    }
    model = model or default_models.get(provider, 'gpt-4o-mini')
    return OpenAICompatibleProvider(
        model=model, api_key=api_key, base_url=base_url, provider=provider,
    )
