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


def _atualizar_exame_com_fallback(supabase, exame_id, payload: dict):
    dados = _para_maiusculo(dict(payload))
    campos_rotulo = ("nome", "nome_exame", "tipo_exame", "descricao", "titulo")

    for _ in range(30):
        try:
            res = supabase.table("tipos_exames").update(dados).eq("id", exame_id).execute()
            if getattr(res, "data", None) is not None and len(res.data) == 0:
                raise RuntimeError("Nenhuma linha alterada em 'tipos_exames' (verifique ID ou políticas RLS).")
            return res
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

    return supabase.table("tipos_exames").update(dados).eq("id", exame_id).execute()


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

    tab1, tab2, tab3 = st.tabs([
        "Exames Cadastrados",
        "+ Cadastrar Novo Exame",
        "✏️ Editar / Excluir Exame",
    ])

    exames = _buscar_tabela("tipos_exames")

    with tab1:
        col_t, col_b = st.columns([4, 1])
        with col_t:
            st.subheader("Exames Cadastrados")
        with col_b:
            if st.button("🔄 Atualizar", key="btn_atualizar_exames", use_container_width=True):
                _limpar_cache_exames()
                st.rerun()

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

    with tab3:
        st.subheader("Editar ou Excluir Exame")
        if not exames:
            st.info("Nenhum exame cadastrado para editar ou excluir.")
        else:
            mapa_exames = {}
            opcoes_ids = []
            for ex in exames:
                ex_id_raw = ex.get("id")
                if ex_id_raw is None:
                    continue
                chave_ex = str(ex_id_raw)
                mapa_exames[chave_ex] = ex
                opcoes_ids.append(chave_ex)

            def _fmt_exame(chave: str) -> str:
                obj = mapa_exames.get(chave, {})
                nome_e = _obter_nome_exame(obj)
                tuss_e = str(obj.get("codigo_tuss") or obj.get("tuss") or obj.get("codigo") or "").strip().upper()
                val_e = _obter_validade_meses(obj)
                partes = [p for p in (f"TUSS {tuss_e}" if tuss_e else "", f"{val_e}M") if p]
                return f"{nome_e} ({' • '.join(partes)})" if partes else nome_e

            exame_sel_chave = st.selectbox(
                "Selecione o Exame",
                options=opcoes_ids,
                format_func=_fmt_exame,
                key="select_exame_editar_excluir",
            )
            exame_atual = mapa_exames.get(exame_sel_chave, {})

            tuss_ini = str(
                exame_atual.get("codigo_tuss") or exame_atual.get("tuss") or exame_atual.get("codigo") or ""
            ).strip().upper()
            obs_ini = str(
                exame_atual.get("observacoes") or exame_atual.get("observacao") or ""
            ).strip().upper()

            with st.form(f"form_editar_exame_{exame_sel_chave}"):
                ed_nome = st.text_input(
                    "Nome do Exame *",
                    value=_obter_nome_exame(exame_atual) if _obter_nome_exame(exame_atual) != "—" else "",
                    key=f"ed_ex_nome_{exame_sel_chave}",
                )
                ed_tuss = st.text_input(
                    "Código TUSS",
                    value=tuss_ini,
                    key=f"ed_ex_tuss_{exame_sel_chave}",
                )
                ed_val = st.number_input(
                    "Validade (meses)",
                    min_value=1,
                    value=_obter_validade_meses(exame_atual),
                    step=1,
                    key=f"ed_ex_val_{exame_sel_chave}",
                )
                ed_obs = st.text_area(
                    "Observações",
                    value=obs_ini,
                    key=f"ed_ex_obs_{exame_sel_chave}",
                )

                col_sal, col_exc = st.columns(2)
                salvar_ed = col_sal.form_submit_button("💾 Salvar Alterações", type="primary", use_container_width=True)
                excluir_ed = col_exc.form_submit_button("🗑️ Excluir Exame", use_container_width=True)

            if salvar_ed:
                nome_l = str(ed_nome or "").strip().upper()
                if not nome_l:
                    st.warning("Preencha o campo obrigatório: Nome do Exame.")
                else:
                    try:
                        tuss_l = str(ed_tuss or "").strip().upper()
                        obs_l = str(ed_obs or "").strip().upper()
                        meses_int = int(ed_val)

                        payload_upd = {
                            "nome": nome_l,
                            "nome_exame": nome_l,
                            "tipo_exame": nome_l,
                            "descricao": nome_l,
                            "titulo": nome_l,
                            "codigo_tuss": tuss_l,
                            "tuss": tuss_l,
                            "periodicidade_meses": meses_int,
                            "validade_meses": meses_int,
                            "periodicidade": meses_int,
                            "observacoes": obs_l,
                            "observacao": obs_l,
                        }
                        _atualizar_exame_com_fallback(supabase, exame_atual.get("id"), payload_upd)
                        st.session_state[CHAVE_MSG_EXAME] = {
                            "tipo": "success",
                            "texto": f"EXAME '{nome_l}' ATUALIZADO COM SUCESSO!",
                        }
                        _limpar_cache_exames()
                        st.rerun()
                    except Exception as err:
                        st.error(f"Erro ao atualizar exame: {err}")

            if excluir_ed:
                try:
                    res_del = supabase.table("tipos_exames").delete().eq("id", exame_atual.get("id")).execute()
                    if getattr(res_del, "data", None) is not None and len(res_del.data) == 0:
                        raise RuntimeError("Nenhum registro excluído em 'tipos_exames' (verifique políticas RLS).")
                    st.session_state[CHAVE_MSG_EXAME] = {
                        "tipo": "success",
                        "texto": "EXAME EXCLUÍDO COM SUCESSO!",
                    }
                    _limpar_cache_exames()
                    st.rerun()
                except Exception as err:
                    st.error(f"Erro ao excluir exame: {err}")


render_exames = render_exames
