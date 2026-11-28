"""문서 화면: 문서는 플랫폼이 아니라 데이터 플랫폼에 있다. 여기서는 내가 볼 수 있는 컬렉션과 사용 방법만 보여준다."""
import streamlit as st

import api
from ui_common import show_error


def page_documents():
    st.header("📚 문서 (데이터 플랫폼)")
    st.caption("에이전트가 쓰는 문서는 모두 **데이터 플랫폼**에 있습니다. 이 플랫폼은 문서를 저장하지 않고, "
               "에이전트가 대화하는 사람의 신원으로 데이터 플랫폼에서 검색합니다. 어떤 문서를 볼 수 있는지도 데이터 플랫폼이 판단합니다.")
    st.link_button("📤 문서 올리기 · 관리 (데이터 플랫폼 포털)", api.DATA_PORTAL_URL)

    st.subheader("내가 볼 수 있는 컬렉션")
    try:
        cols = api.doc_collections()
    except api.ApiError as e:
        st.warning("데이터 플랫폼 문서 커넥터에 연결할 수 없습니다. 관리자에게 커넥터(dp_docs) 상태를 확인해 달라고 하세요.")
        return show_error(e)
    st.dataframe(
        [{"ID": c["id"], "이름": c["name"], "내가 볼 수 있는 문서": c["documents"],
          "담당 부서": c["owner_department"] or "회사 공용", "설명": c["description"]} for c in cols],
        hide_index=True, width="stretch",
    )
    st.markdown(
        "**에이전트에서 쓰는 방법**\n"
        "1. 에이전트에 문서 도구 `dp_docs__search_documents`(질문과 관련된 본문 조각 검색)와 "
        "`dp_docs__read_document`(문서 본문)를 붙입니다.\n"
        "2. **문서 검색 범위**에서 컬렉션을 고르면 그 컬렉션에서만 찾습니다 (비우면 전체).\n"
        "3. 같은 에이전트라도 묻는 사람의 등급·부서에 따라 찾아지는 문서가 다릅니다."
    )
