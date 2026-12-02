from datetime import date, datetime
import re
import pandas as pd
import streamlit as st

from database import get_supabase
from ui_components import render_cabecalho_modulo

CHAVE_MSG_TREINAMENTO = "msg_feedback_treinamento"


@st.cache_data(ttl=15, show_spinner=False)
def _buscar_tabela(nome_tabela: str) -> list[dict]:
    supabase = get_supabase()
    try:
        res = supabase.table(nome_tabela).select("*").execute()
        return res.data or []
    except Exception:
        return []


def _limpar_cache_treinamentos() -> None:
    st.cache_data.clear()


def _para_maiusculo(valor):
    if isinstance(valor, str):
        return valor.strip().upper()
    if isinstance(valor, list):
        return [_para_maiusculo(item) for item in valor]
    if isinstance(valor, dict):
        return {k: _para_maiusculo(v) for k, v in valor.items()}
    return valor


def _parse_data(valor) -> date | None:
    if not valor:
        return None
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    texto = str(valor).strip()[:10]
    if not texto:
        return None
    for fmt in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(texto, fmt).date()
        except ValueError:
            continue
    return None


def _formatar_data_br(valor) -> str:
    dt = _parse_data(valor)
    return dt.strftime("%d/%m/%Y") if dt else "—"


def _somar_meses(data_base: date, meses: int) -> date:
    meses = max(1, int(meses))
    ano = data_base.year + (data_base.month - 1 + meses) // 12
    mes = (data_base.month - 1 + meses) % 12 + 1
    ultimos_dias = [
        31,
        29 if (ano % 4 == 0 and (ano % 100 != 0 or ano % 400 == 0)) else 28,
        31, 30, 31, 30, 31, 31, 30, 31, 30, 31,
    ]
    dia = min(data_base.day, ultimos_dias[mes - 1])
    return date(ano, mes, dia)


def _extrair_coluna_pgrst204(msg: str) -> str | None:
    match = re.search(r"Could not find the '([^']+)' column", msg)
    if match:
        return match.group(1).strip()
    match_alt = re.search(r"column ['\"]([^'\"]+)['\"]", msg)
    if match_alt:
        return match_alt.group(1).strip()
    return None


def _inserir_com_fallback(supabase, tabela: str, payload: dict, protegidas: set[str]):
    dados = _para_maiusculo(dict(payload))
    for _ in range(25):
        try:
            return supabase.table(tabela).insert(dados).execute()
        except Exception as e:
            msg = str(e)
            col_invalida = _extrair_coluna_pgrst204(msg)
            if col_invalida and col_invalida in dados and col_invalida not in protegidas:
                dados.pop(col_invalida)
                continue
            raise
    return supabase.table(tabela).insert(dados).execute()


def _obter_nome_treinamento(reg: dict) -> str:
    for campo in ("nome_treinamento", "nome", "titulo", "curso", "descricao"):
        val = str(reg.get(campo) or "").strip().upper()
        if val:
            return val
    return "—"


def _obter_capacitacao(reg: dict) -> str:
    for campo in ("tipo_treinamento", "capacitacao", "tipo_capacitacao"):
        val = str(reg.get(campo) or "").strip().upper()
        if val:
            return val
    return "—"


def _exibir_mensagem_pendente() -> None:
    msg_info = st.session_state.pop(CHAVE_MSG_TREINAMENTO, None)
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


def render_treinamentos(*args, **kwargs) -> None:
    render_cabecalho_modulo("🎓 Cadastro de Treinamentos")
    _exibir_mensagem_pendente()

    try:
        supabase = get_supabase()
    except Exception as e:
        st.error(f"Erro ao conectar com o Supabase: {e}")
        return

    tab1, tab2 = st.tabs([
        "Treinamentos Cadastrados",
        "+ Cadastrar Novo Treinamento",
    ])

    with tab1:
        col_t, col_b = st.columns([4, 1])
        with col_t:
            st.subheader("Treinamentos Cadastrados")
        with col_b:
            if st.button("🔄 Atualizar", key="btn_atualizar_treinamentos", use_container_width=True):
                _limpar_cache_treinamentos()
                st.rerun()

        treinamentos = _buscar_tabela("treinamentos")
        if treinamentos:
            linhas = []
            for tr in treinamentos:
                modalidade_val = str(tr.get("modalidade") or "—").strip().upper() or "—"
                capacitacao_val = _obter_capacitacao(tr)
                carga_raw = tr.get("carga_horaria")
                carga_val = str(carga_raw).strip().upper() if carga_raw not in (None, "") else "—"
                validade_raw = tr.get("validade_meses") if tr.get("validade_meses") is not None else tr.get("periodicidade_meses")
                validade_val = int(float(validade_raw)) if validade_raw not in (None, "") else "—"
                venc_val = _formatar_data_br(tr.get("data_vencimento") or tr.get("validade"))
                status_val = str(tr.get("status") or "ATIVO").strip().upper() or "ATIVO"

                linhas.append({
                    "Treinamento": _obter_nome_treinamento(tr),
                    "Modalidade": modalidade_val,
                    "Capacitação": capacitacao_val,
                    "Carga Horária (h)": carga_val,
                    "Validade (meses)": validade_val,
                    "Vencimento": venc_val,
                    "Status": status_val,
                })
            st.dataframe(pd.DataFrame(linhas), use_container_width=True, hide_index=True)
        else:
            st.info("Nenhum treinamento cadastrado.")

    with tab2:
        st.subheader("Novo Treinamento")
        with st.form("form_novo_treinamento", clear_on_submit=True):
            c1, c2, c3 = st.columns(3)
            with c1:
                nome_treinamento = st.text_input(
                    "Nome / Tipo do Treinamento *",
                    placeholder="EX: NR-11 OPERAÇÃO DE EMPILHADEIRA",
                )
            with c2:
                modalidade = st.selectbox(
                    "Modalidade",
                    options=["PRESENCIAL", "EAD / ONLINE", "HÍBRIDO"],
                    index=0,
                )
            with c3:
                validade_meses = st.number_input(
                    "Validade Padrão (meses)",
                    min_value=1,
                    value=12,
                    step=1,
                )

            c4, c5, c6 = st.columns(3)
            with c4:
                tipo_capacitacao = st.text_input(
                    "Tipo de Capacitação",
                    placeholder="EX: FORMAÇÃO / RECICLAGEM",
                )
            with c5:
                carga_horaria = st.number_input(
                    "Carga Horária (horas)",
                    min_value=1,
                    value=8,
                    step=1,
                )
            with c6:
                status_trein = st.selectbox(
                    "Status",
                    options=["ATIVO", "INATIVO"],
                    index=0,
                )

            if st.form_submit_button("💾 Salvar Treinamento"):
                nome_limpo = str(nome_treinamento or "").strip().upper()
                cap_limpa = str(tipo_capacitacao or "").strip().upper()
                mod_limpa = str(modalidade or "PRESENCIAL").strip().upper()
                st_limpo = str(status_trein or "ATIVO").strip().upper()
                meses_int = int(validade_meses)
                horas_int = int(carga_horaria)

                if not nome_limpo:
                    st.warning("Preencha o campo obrigatório: Nome / Tipo do Treinamento.")
                else:
                    try:
                        venc_previsto = _somar_meses(date.today(), meses_int)
                        payload_trein = {
                            "nome_treinamento": nome_limpo,
                            "nome": nome_limpo,
                            "titulo": nome_limpo,
                            "modalidade": mod_limpa,
                            "tipo_treinamento": cap_limpa,
                            "capacitacao": cap_limpa,
                            "tipo_capacitacao": cap_limpa,
                            "carga_horaria": horas_int,
                            "validade_meses": meses_int,
                            "periodicidade_meses": meses_int,
                            "data_vencimento": str(venc_previsto),
                            "validade": str(venc_previsto),
                            "status": st_limpo,
                        }
                        _inserir_com_fallback(
                            supabase,
                            "treinamentos",
                            payload_trein,
                            protegidas={"nome_treinamento", "nome", "titulo"},
                        )

                        st.session_state[CHAVE_MSG_TREINAMENTO] = {
                            "tipo": "success",
                            "texto": f"Treinamento '{nome_limpo}' salvo com sucesso em MAIÚSCULO!",
                        }
                        _limpar_cache_treinamentos()
                        st.rerun()
                    except Exception as err:
                        st.error(f"Erro ao salvar treinamento: {err}")


render_treinamentos = render_treinamentos
