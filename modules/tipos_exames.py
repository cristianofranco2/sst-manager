import re
import pandas as pd
import streamlit as st

from database import get_supabase
from ui_components import render_cabecalho_modulo

CHAVE_MSG_EXAME = "msg_feedback_exame"


@st.cache_data(ttl=15, show_spinner=False)
def _buscar_tabela(nome_tabela: str) -> list[dict]:
    supabase = get_supabase()
    try:
        res = supabase.table(nome_tabela).select("*").execute()
        return res.data or []
    except Exception:
        return []


def _limpar_cache_exames() -> None:
    st.cache_data.clear()


def _para_maiusculo(valor):
    if isinstance(valor, str):
        return valor.strip().upper()
    if isinstance(valor, list):
        return [_para_maiusculo(item) for item in valor]
    if isinstance(valor, dict):
        return {k: _para_maiusculo(v) for k, v in valor.items()}
    return valor


def _extrair_coluna_pgrst204(msg: str) -> str | None:
    match = re.search(r"Could not find the '([^']+)' column", msg)
    if match:
        return match.group(1).strip()
    match_alt = re.search(r"column ['\"]([^'\"]+)['\"]", msg)
    if match_alt:
        return match_alt.group(1).strip()
    return None


def _obter_nome_exame(item: dict) -> str:
    for campo in ("nome", "nome_exame", "tipo_exame", "descricao", "titulo"):
        val = str(item.get(campo) or "").strip().upper()
        if val:
            return val
    return "—"


def _obter_validade_meses(item: dict) -> int:
    for campo in ("periodicidade_meses", "validade_meses", "periodicidade", "meses_validade"):
        val = item.get(campo)
        if val is not None and str(val).strip() != "":
            try:
                num = int(float(val))
                if num > 0:
                    return num
            except Exception:
                continue
    return 12


def _inserir_exame_com_fallback(supabase, payload: dict):
    dados = _para_maiusculo(dict(payload))
    campos_rotulo = ("nome", "nome_exame", "tipo_exame", "descricao", "titulo")

    for _ in range(30):
        try:
            return supabase.table("tipos_exames").insert(dados).execute()
        except Exception as e:
            msg = str(e)
            col_invalida = _extrair_coluna_pgrst204(msg)
            if col_invalida and col_invalida in dados:
                restantes_rotulo = [c for c in campos_rotulo if c in dados and c != col_invalida]
                if col_invalida in campos_rotulo and not restantes_rotulo:
                    raise
                dados.pop(col_invalida)
                continue
            raise

    return supabase.table("tipos_exames").insert(dados).execute()


def _exibir_mensagem_pendente() -> None:
    msg_info = st.session_state.pop(CHAVE_MSG_EXAME, None)
    if not msg_info:
        return
    tipo = msg_info.get("tipo", "success")
    texto = msg_info.get("texto", "")
    if not texto:
        return
    if tipo == "warning":
        st.warning(texto)
    elif tipo == "error":
        st.error(texto)
    else:
        st.success(texto)


def render_exames(*args, **kwargs) -> None:
    render_cabecalho_modulo("📋 Cadastro de Exames")
    _exibir_mensagem_pendente()

    try:
        supabase = get_supabase()
    except Exception as e:
        st.error(f"Erro ao conectar com o Supabase: {e}")
        return

    tab1, tab2 = st.tabs([
        "Exames Cadastrados",
        "+ Cadastrar Novo Exame",
    ])

    with tab1:
        col_t, col_b = st.columns([4, 1])
        with col_t:
            st.subheader("Exames Cadastrados")
        with col_b:
            if st.button("🔄 Atualizar", key="btn_atualizar_exames", use_container_width=True):
                _limpar_cache_exames()
                st.rerun()

        exames = _buscar_tabela("tipos_exames")
        if exames:
            linhas = []
            for ex in exames:
                tuss_val = str(
                    ex.get("codigo_tuss") or ex.get("tuss") or ex.get("codigo") or "—"
                ).strip().upper()
                obs_val = str(
                    ex.get("observacoes") or ex.get("observacao") or "—"
                ).strip().upper()
                linhas.append({
                    "Nome do Exame": _obter_nome_exame(ex),
                    "Código TUSS": tuss_val or "—",
                    "Validade (meses)": _obter_validade_meses(ex),
                    "Observações": obs_val or "—",
                })
            st.dataframe(pd.DataFrame(linhas), use_container_width=True, hide_index=True)
        else:
            st.info("Nenhum exame cadastrado.")

    with tab2:
        st.subheader("Cadastrar Novo Exame")
        with st.form("form_novo_exame", clear_on_submit=True):
            nome_exame = st.text_input("Nome do Exame *", placeholder="EX: AUDIOMETRIA, SANGUE")
            codigo_tuss = st.text_input("Código TUSS", placeholder="EX: 40101010")
            validade_meses = st.number_input(
                "Validade (meses)",
                min_value=1,
                value=12,
                step=1,
            )
            observacoes = st.text_area("Observações", placeholder="OBSERVAÇÕES DO EXAME")

            if st.form_submit_button("💾 Salvar Exame"):
                nome_limpo = str(nome_exame or "").strip().upper()
                tuss_limpo = str(codigo_tuss or "").strip().upper()
                obs_limpa = str(observacoes or "").strip().upper()
                meses_int = int(validade_meses)

                if not nome_limpo:
                    st.warning("Preencha o campo obrigatório: Nome do Exame.")
                else:
                    try:
                        payload_exame = {
                            "nome": nome_limpo,
                            "nome_exame": nome_limpo,
                            "tipo_exame": nome_limpo,
                            "descricao": nome_limpo,
                            "titulo": nome_limpo,
                            "codigo_tuss": tuss_limpo,
                            "tuss": tuss_limpo,
                            "periodicidade_meses": meses_int,
                            "validade_meses": meses_int,
                            "periodicidade": meses_int,
                            "observacoes": obs_limpa,
                            "observacao": obs_limpa,
                        }
                        _inserir_exame_com_fallback(supabase, payload_exame)

                        st.session_state[CHAVE_MSG_EXAME] = {
                            "tipo": "success",
                            "texto": f"EXAME '{nome_limpo}' SALVO COM SUCESSO!",
                        }
                        _limpar_cache_exames()
                        st.rerun()
                    except Exception as err:
                        st.error(f"Erro ao salvar exame: {err}")


render_exames = render_exames
