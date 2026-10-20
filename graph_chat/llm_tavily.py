# 使用AI大模型

import os

from langchain_community.tools import TavilySearchResults
from langchain_openai import ChatOpenAI
from langchain_community.chat_models.tongyi import ChatTongyi

# llm = ChatOpenAI(
#     temperature=0,
#     model="GLM-4-0520",
#     openai_api_key="4afc2ced3f174bc89dd17b3e47d2586d.qqcyAW2zEEqj5rY3",
#     openai_api_base="https://open.bigmodel.cn/api/paas/v4/",
# )

#llm = ChatTongyi(model="qwen3.8-max")

llm=ChatOpenAI(
    model = "qwen3.8-max",

    base_url="https://dashscope.aliyuncs.com/compatible-mode/v1"
)

# llm = ChatOpenAI(  # openai的
#     temperature=0,
#     model='qwen3.8-max',
#     api_key="sk-ws-H.EMLDXRX.GiEP.MEQCIFXNRjAVohlAVGMZrZI37bmqrN44fsyMfDOVqArTi_zTAiAx4fwP7Ck8vx-2FARyJV3hnV_Gsi9U28_8K9OVot1qlg",
#     base_url="https://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/compatible-mode/v1")

# llm = ChatOpenAI(   # 用的自己的服务器部署的大模型
#     temperature=0.8,
#     model="Qwen-7B",
#     openai_api_key="EMPTY",
#     openai_api_base="http://localhost:6006/v1"
# )

# llm = ChatOpenAI(  # openai的
#     temperature=0,
#     model='gpt-4o',
#     api_key="sk-doD81WgxSoF9A6xYzhgW7GUh5frRwPETI8mDq3ce4UaWnCPF",
#     base_url="https://xiaoai.plus/v1")

# llm = ChatOpenAI(  # openai的
#     temperature=0,
#     model='claude-3-7-sonnet-20250219',
#     api_key="sk-doD81WgxSoF9A6xYzhgW7GUh5frRwPETI8mDq3ce4UaWnCPF",
#     base_url="https://xiaoai.plus/v1")

# llm = ChatOpenAI(
#     temperature=0,
#     model='deepseek-chat',
#     api_key="sk-6c90758171ea4cf799171ec689a26444",
#     base_url="https://api.deepseek.com")


# 初始化搜索工具，限制结果数量为2
os.environ["TAVILY_API_KEY"] = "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"
tavily_tool = TavilySearchResults(max_results=1)