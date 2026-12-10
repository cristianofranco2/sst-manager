from datetime import date
import re
import pandas as pd
import streamlit as st

from database import get_supabase
from ui_components import render_cabecalho_modulo

CHAVE_MSG_UNIFORME = "msg_feedback_uniforme"
MSG_BLOQUEIO_SALDO = "Para edição ou exclusão o saldo do item precisa estar zerado"
COLUNAS_QTD_CANDIDATAS = ("quantidade_disponivel", "quantidade", "saldo", "qtd_disponivel", "qtd")
OPCOES_TAMANHO_PADRAO = (
    "PP", "P", "M", "G", "GG", "XG", "EXG", "ÚNICO",
    "34", "36", "38", "40", "42", "44", "46", "48", "50", "52", "54",
)


@st.cache_data(ttl=15, show_spinner=False)
def _buscar_tabela(nome_tabela: str) -> list[dict]:
    supabase = get_supabase()
    try:
        res = supabase.table(nome_tabela).select("*").execute()
        return res.data or []
    except Exception:
        return []


def _limpar_cache_uniformes() -> None:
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


def _inserir_com_fallback(supabase, tabela: str, payload: dict, protegidas: set[str]):
    dados = _para_maiusculo(dict(payload))
    for _ in range(20):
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


def _atualizar_com_fallback(supabase, tabela: str, registro_id, payload: dict, protegidas: set[str]):
    dados = _para_maiusculo(dict(payload))
    for _ in range(20):
        try:
            res = supabase.table(tabela).update(dados).eq("id", registro_id).execute()
            if getattr(res, "data", None) is not None and len(res.data) == 0:
                raise RuntimeError(f"Nenhuma linha alterada em '{tabela}' (verifique ID ou políticas RLS).")
            return res
        except Exception as e:
            msg = str(e)
            col_invalida = _extrair_coluna_pgrst204(msg)
            if col_invalida and col_invalida in dados and col_invalida not in protegidas:
                dados.pop(col_invalida)
                continue
            raise
    return supabase.table(tabela).update(dados).eq("id", registro_id).execute()


def _obter_qtd_lote(lote: dict) -> int:
    for col in COLUNAS_QTD_CANDIDATAS:
        if col in lote and lote[col] is not None:
            try:
                return int(float(lote[col]))
            except Exception:
                continue
    return 0


def _calcular_saldos_uniformes(lotes: list[dict]) -> dict[str, int]:
    saldos: dict[str, int] = {}
    for lote in lotes:
        uid = str(lote.get("uniforme_id") or "").strip()
        if uid:
            saldos[uid] = saldos.get(uid, 0) + _obter_qtd_lote(lote)
    return saldos


def _exibir_mensagem_pendente() -> None:
    msg_info = st.session_state.pop(CHAVE_MSG_UNIFORME, None)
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


def _obter_opcoes_tamanho(uniformes: list[dict]) -> list[str]:
    opcoes = list(OPCOES_TAMANHO_PADRAO)
    vistos = {o.strip().upper() for o in opcoes}
    for u in uniformes:
        tam = str(u.get("tamanho") or "").strip().upper()
        if tam and tam not in vistos:
            vistos.add(tam)
            opcoes.append(tam)
    return opcoes


def _montar_payload_uniforme(
    sku_limpo: str,
    desc_limpa: str,
    tam_limpo: str,
    durabilidade_dias: int,
    estoque_minimo: int,
) -> dict:
    return {
        "codigo_sku": sku_limpo,
        "sku": sku_limpo,
        "descricao": desc_limpa,
        "nome": desc_limpa,
        "tamanho": tam_limpo,
        "durabilidade_dias": int(durabilidade_dias),
        "durabilidade": int(durabilidade_dias),
        "tipo": "UNIFORME",
        "tipo_item": "UNIFORME",
        "tipo_aplicacao": "UNIFORME",
        "classificacao_epi": "UNIFORME",
        "modelo_recibo": "UNIFORME",
        "aplicacao_finalidade": "UNIFORME",
        "finalidade": "UNIFORME",
        "aplicacao": "UNIFORME",
        "categoria": "UNIFORME",
        "estoque_minimo": int(estoque_minimo),
    }


def render_uniformes(*args, **kwargs) -> None:
    render_cabecalho_modulo("👕 Cadastro de Uniformes")
    _exibir_mensagem_pendente()

    try:
        supabase = get_supabase()
    except Exception as e:
        st.error(f"Erro ao conectar com o Supabase: {e}")
        return

    uniformes = _buscar_tabela("uniformes")
    lotes_inv = _buscar_tabela("inventario_epi")
    saldos_uniformes = _calcular_saldos_uniformes(lotes_inv)
    opcoes_tamanho = _obter_opcoes_tamanho(uniformes)

    tab1, tab2, tab3 = st.tabs([
        "Uniformes Cadastrados",
        "➕ Cadastrar Novo Uniforme",
        "✏️ Editar / Excluir Uniforme",
    ])

    with tab1:
        col_t, col_b = st.columns([4, 1])
        with col_t:
            st.subheader("Uniformes Cadastrados")
        with col_b:
            if st.button("🔄 Atualizar", key="btn_atualizar_uniformes", use_container_width=True):
                _limpar_cache_uniformes()
                st.rerun()

        if uniformes:
            linhas = []
            for u in uniformes:
                uid = str(u.get("id") or "").strip()
                dur_val = (
                    u.get("durabilidade_dias")
                    if u.get("durabilidade_dias") is not None
                    else u.get("durabilidade")
                )
                tipo_val = str(u.get("tipo") or u.get("tipo_item") or u.get("modelo_recibo") or "UNIFORME").strip().upper()
                linhas.append({
                    "Código SKU": str(u.get("codigo_sku") or u.get("sku") or "—").strip().upper(),
                    "Descrição": str(u.get("descricao") or u.get("nome") or "—").strip().upper(),
                    "Tamanho": str(u.get("tamanho") or "—").strip().upper(),
                    "Tipo / Finalidade": tipo_val or "UNIFORME",
                    "Durabilidade (dias)": int(dur_val) if dur_val is not None else 180,
                    "Categoria": "UNIFORME",
                    "Estoque Mínimo": int(u.get("estoque_minimo") or 0),
                    "Saldo Inventário": saldos_uniformes.get(uid, 0),
                })
            st.dataframe(pd.DataFrame(linhas), use_container_width=True, hide_index=True)
        else:
            st.info("Nenhum uniforme cadastrado.")

    with tab2:
        st.subheader("Cadastrar Novo Uniforme")
        st.caption("Todo item cadastrado aqui já é gravado como **UNIFORME**.")

        with st.form("form_novo_uniforme", clear_on_submit=True):
            c1, c2, c3 = st.columns(3)
            with c1:
                codigo_sku = st.text_input("Código SKU *", placeholder="EX: UNI-CAM-001")
            with c2:
                descricao = st.text_input("Descrição do Uniforme *", placeholder="EX: CAMISETA OPERACIONAL")
            with c3:
                idx_padrao = opcoes_tamanho.index("G") if "G" in opcoes_tamanho else 0
                tamanho = st.selectbox(
                    "Tamanho",
                    options=opcoes_tamanho,
                    index=idx_padrao,
                )

            c4, c5, c6 = st.columns(3)
            with c4:
                durabilidade_dias = st.number_input(
                    "Durabilidade (dias) *",
                    min_value=1,
                    value=180,
                    step=1,
                )
            with c5:
                estoque_minimo = st.number_input(
                    "Estoque Mínimo",
                    min_value=0,
                    value=5,
                    step=1,
                )
            with c6:
                quantidade_inicial = st.number_input(
                    "Quantidade Inicial (alimenta Inventário)",
                    min_value=0,
                    value=0,
                    step=1,
                )

            st.markdown("**Categoria:** `UNIFORME` *(fixa para emissão de recibos)*")

            if st.form_submit_button("💾 Salvar Uniforme"):
                sku_limpo = codigo_sku.strip().upper()
                desc_limpa = descricao.strip().upper()
                tam_limpo = str(tamanho or "").strip().upper()
                cat_limpa = "UNIFORME"

                if not sku_limpo or not desc_limpa:
                    st.warning("Preencha todos os campos obrigatórios: Código SKU e Descrição do Uniforme.")
                else:
                    try:
                        payload_uni = _montar_payload_uniforme(
                            sku_limpo=sku_limpo,
                            desc_limpa=desc_limpa,
                            tam_limpo=tam_limpo,
                            durabilidade_dias=int(durabilidade_dias),
                            estoque_minimo=int(estoque_minimo),
                        )
                        res_uni = _inserir_com_fallback(
                            supabase,
                            "uniformes",
                            payload_uni,
                            protegidas={"codigo_sku", "descricao", "tipo", "tipo_item"},
                        )

                        uni_id = None
                        if res_uni and getattr(res_uni, "data", None):
                            uni_id = res_uni.data[0].get("id")

                        if int(quantidade_inicial) > 0 and uni_id is not None:
                            payload_inv = {
                                "uniforme_id": uni_id,
                                "tipo": "UNIFORME",
                                "tipo_item": "UNIFORME",
                                "categoria": cat_limpa,
                                "codigo_lote": f"INICIAL-{sku_limpo}",
                                "quantidade_disponivel": int(quantidade_inicial),
                                "data_entrada": str(date.today()),
                                "observacoes": "SALDO INICIAL NO CADASTRO DO UNIFORME - UNIFORME",
                            }
                            _inserir_com_fallback(
                                supabase,
                                "inventario_epi",
                                payload_inv,
                                protegidas={"uniforme_id", "quantidade_disponivel"},
                            )

                        st.session_state[CHAVE_MSG_UNIFORME] = {
                            "tipo": "success",
                            "texto": f"UNIFORME '{desc_limpa}' ({sku_limpo}) SALVO COMO UNIFORME!",
                        }
                        _limpar_cache_uniformes()
                        st.rerun()
                    except Exception as err:
                        st.error(f"Erro ao salvar Uniforme no Supabase: {err}")

    with tab3:
        st.subheader("Editar ou Excluir Uniforme")
        if not uniformes:
            st.info("Nenhum uniforme cadastrado para editar ou excluir.")
        else:
            mapa_uniformes = {}
            opcoes_ids = []
            for u in uniformes:
                uid_raw = u.get("id")
                if uid_raw is None:
                    continue
                chave_u = str(uid_raw)
                mapa_uniformes[chave_u] = u
                opcoes_ids.append(chave_u)

            def _fmt_uni(chave: str) -> str:
                obj = mapa_uniformes.get(chave, {})
                sku = str(obj.get("codigo_sku") or obj.get("sku") or "—").strip().upper()
                desc = str(obj.get("descricao") or obj.get("nome") or "UNIFORME").strip().upper()
                tam = str(obj.get("tamanho") or "—").strip().upper()
                sld = saldos_uniformes.get(chave, 0)
                return f"{desc} ({tam}) — SKU {sku} (Saldo: {sld})"

            uni_sel_chave = st.selectbox(
                "Selecione o Uniforme",
                options=opcoes_ids,
                format_func=_fmt_uni,
                key="select_uniforme_editar_excluir",
            )
            uni_atual = mapa_uniformes.get(uni_sel_chave, {})
            saldo_atual = saldos_uniformes.get(uni_sel_chave, 0)

            if saldo_atual > 0:
                st.warning(f"{MSG_BLOQUEIO_SALDO} (Saldo atual no inventário: {saldo_atual}).")
            else:
                dur_ini = (
                    uni_atual.get("durabilidade_dias")
                    if uni_atual.get("durabilidade_dias") is not None
                    else uni_atual.get("durabilidade")
                )
                tam_ini = str(uni_atual.get("tamanho") or "G").strip().upper()
                idx_tam = opcoes_tamanho.index(tam_ini) if tam_ini in opcoes_tamanho else 0

                with st.form(f"form_editar_uniforme_{uni_sel_chave}"):
                    c1, c2, c3 = st.columns(3)
                    with c1:
                        ed_sku = st.text_input(
                            "Código SKU *",
                            value=str(uni_atual.get("codigo_sku") or uni_atual.get("sku") or "").strip().upper(),
                            key=f"ed_uni_sku_{uni_sel_chave}",
                        )
                    with c2:
                        ed_desc = st.text_input(
                            "Descrição do Uniforme *",
                            value=str(uni_atual.get("descricao") or uni_atual.get("nome") or "").strip().upper(),
                            key=f"ed_uni_desc_{uni_sel_chave}",
                        )
                    with c3:
                        ed_tam = st.selectbox(
                            "Tamanho",
                            options=opcoes_tamanho,
                            index=idx_tam,
                            key=f"ed_uni_tam_{uni_sel_chave}",
                        )

                    c4, c5 = st.columns(2)
                    with c4:
                        ed_dur = st.number_input(
                            "Durabilidade (dias) *",
                            min_value=1,
                            value=max(1, int(dur_ini)) if dur_ini is not None else 180,
                            step=1,
                            key=f"ed_uni_dur_{uni_sel_chave}",
                        )
                    with c5:
                        ed_est_min = st.number_input(
                            "Estoque Mínimo",
                            min_value=0,
                            value=max(0, int(uni_atual.get("estoque_minimo") or 0)),
                            step=1,
                            key=f"ed_uni_estmin_{uni_sel_chave}",
                        )

                    col_sal, col_exc = st.columns(2)
                    salvar_ed = col_sal.form_submit_button("💾 Salvar Alterações", type="primary", use_container_width=True)
                    excluir_ed = col_exc.form_submit_button("🗑️ Excluir Uniforme", use_container_width=True)

                if salvar_ed:
                    lotes_fresh = _buscar_tabela("inventario_epi")
                    if _calcular_saldos_uniformes(lotes_fresh).get(uni_sel_chave, 0) > 0:
                        st.session_state[CHAVE_MSG_UNIFORME] = {"tipo": "warning", "texto": MSG_BLOQUEIO_SALDO}
                        st.rerun()

                    sku_l = ed_sku.strip().upper()
                    desc_l = ed_desc.strip().upper()
                    if not sku_l or not desc_l:
                        st.warning("Preencha todos os campos obrigatórios: Código SKU e Descrição do Uniforme.")
                    else:
                        try:
                            payload_upd = _montar_payload_uniforme(
                                sku_limpo=sku_l,
                                desc_limpa=desc_l,
                                tam_limpo=str(ed_tam or "").strip().upper(),
                                durabilidade_dias=int(ed_dur),
                                estoque_minimo=int(ed_est_min),
                            )
                            _atualizar_com_fallback(
                                supabase,
                                "uniformes",
                                uni_atual.get("id"),
                                payload_upd,
                                protegidas={"codigo_sku", "descricao", "tipo", "tipo_item"},
                            )
                            st.session_state[CHAVE_MSG_UNIFORME] = {
                                "tipo": "success",
                                "texto": f"UNIFORME '{desc_l}' ({sku_l}) ATUALIZADO COM SUCESSO!",
                            }
                            _limpar_cache_uniformes()
                            st.rerun()
                        except Exception as err:
                            st.error(f"Erro ao atualizar Uniforme: {err}")

                if excluir_ed:
                    lotes_fresh = _buscar_tabela("inventario_epi")
                    if _calcular_saldos_uniformes(lotes_fresh).get(uni_sel_chave, 0) > 0:
                        st.session_state[CHAVE_MSG_UNIFORME] = {"tipo": "warning", "texto": MSG_BLOQUEIO_SALDO}
                        st.rerun()

                    try:
                        supabase.table("inventario_epi").delete().eq("uniforme_id", uni_atual.get("id")).execute()
                        res_del = supabase.table("uniformes").delete().eq("id", uni_atual.get("id")).execute()
                        if getattr(res_del, "data", None) is not None and len(res_del.data) == 0:
                            raise RuntimeError("Nenhum registro excluído em 'uniformes' (verifique políticas RLS).")
                        st.session_state[CHAVE_MSG_UNIFORME] = {
                            "tipo": "success",
                            "texto": "UNIFORME EXCLUÍDO COM SUCESSO!",
                        }
                        _limpar_cache_uniformes()
                        st.rerun()
                    except Exception as err:
                        st.error(f"Erro ao excluir Uniforme: {err}")


render_uniformes = render_uniformes
