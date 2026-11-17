from graph_chat.llm_tavily import llm

result = llm.invoke("你好，请简单介绍一下自己")
print(result.content)

# from langchain_core.tools import tool
# from graph_chat.llm_tavily import llm
#
# @tool
# def get_weather(city: str) -> str:
#     """查询城市天气。"""
#     return f"{city}今天晴天"
#
# model_with_tools = llm.bind_tools([get_weather])
#
# result = model_with_tools.invoke("请查询北京天气")
#
# print(result)
# print(result.tool_calls)

# from tools.retriever_vector import embeddings_model
#
# result = embeddings_model.embed_query("怎么才能退票呢")
#
# print(type(result))
# print(len(result))

