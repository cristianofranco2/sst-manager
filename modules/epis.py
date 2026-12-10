from datetime import date, datetime
import re
import pandas as pd
import streamlit as st

from database import get_supabase
from ui_components import render_cabecalho_modulo

DATA_MIN_CALENDARIO = date(1900, 1, 1)
DATA_MAX_CALENDARIO = date(2100, 12, 31)
CHAVE_MSG_EPI = "msg_feedback_epi"
MSG_BLOQUEIO_SALDO = "Para edição ou exclusão o saldo do item precisa estar zerado"
OPCOES_FINALIDADE_EPI = ("USO GERAL", "CAMARA FRIA")
COLUNAS_QTD_CANDIDATAS = ("quantidade_disponivel", "quantidade", "saldo", "qtd_disponivel", "qtd")


@st.cache_data(ttl=15, show_spinner=False)
def _buscar_tabela(nome_tabela: str) -> list[dict]:
    supabase = get_supabase()
    try:
        res = supabase.table(nome_tabela).select("*").execute()
        return res.data or []
    except Exception:
        return []


def _limpar_cache_epis() -> None:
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


def _calcular_saldos_epis(lotes: list[dict]) -> dict[str, int]:
    saldos: dict[str, int] = {}
    for lote in lotes:
        tipo_item = str(lote.get("tipo_item") or lote.get("categoria") or "").strip().upper()
        uid = str(lote.get("uniforme_id") or "").strip()
        eid = str(lote.get("epi_id") or "").strip()
        if tipo_item in ("UNIFORME", "UNIFORMES") or (uid and not eid):
            continue
        if eid:
            saldos[eid] = saldos.get(eid, 0) + _obter_qtd_lote(lote)
    return saldos


def _exibir_mensagem_pendente() -> None:
    msg_info = st.session_state.pop(CHAVE_MSG_EPI, None)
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


def _normalizar_finalidade_epi(valor_raw: str) -> str:
    limpo = " ".join(str(valor_raw or "").strip().upper().split())
    if limpo in ("CAMARA FRIA", "CÂMARA FRIA", "CAMARA_FRIA") or limpo.startswith(("CAMARA FRIA", "CÂMARA FRIA")):
        return "CAMARA FRIA"
    return "USO GERAL"


def _rotulo_finalidade_epi(valor_raw: str) -> str:
    return "Câmara Fria" if _normalizar_finalidade_epi(valor_raw) == "CAMARA FRIA" else "Uso Geral"


def _montar_payload_epi(
    sku_limpo: str,
    desc_limpa: str,
    modelo_limpo: str,
    ca_limpo: str,
    validade_ca: date,
    durabilidade_dias: int,
    finalidade_limpa: str,
    categoria_limpa: str,
    estoque_minimo: int,
) -> dict:
    return {
        "codigo_sku": sku_limpo,
        "sku": sku_limpo,
        "descricao": desc_limpa,
        "nome_epi": desc_limpa,
        "nome": desc_limpa,
        "modelo": modelo_limpo,
        "numero_ca": ca_limpo,
        "ca": ca_limpo,
        "data_validade_ca": str(validade_ca),
        "validade_ca": str(validade_ca),
        "durabilidade_dias": int(durabilidade_dias),
        "durabilidade": int(durabilidade_dias),
        "tipo_item": "EPI",
        "tipo_aplicacao": finalidade_limpa,
        "classificacao_epi": finalidade_limpa,
        "modelo_recibo": "CAMARA_FRIA" if finalidade_limpa == "CAMARA FRIA" else "PADRAO",
        "aplicacao_finalidade": finalidade_limpa,
        "finalidade": finalidade_limpa,
        "aplicacao": finalidade_limpa,
        "categoria": categoria_limpa,
        "estoque_minimo": int(estoque_minimo),
    }


def render_epis() -> None:
    render_cabecalho_modulo("🥽 Cadastro de EPIs")
    _exibir_mensagem_pendente()

    try:
        supabase = get_supabase()
    except Exception as e:
        st.error(f"Erro ao conectar com o Supabase: {e}")
        return

    tab1, tab2, tab3 = st.tabs([
        "EPIs Cadastrados",
        "➕ Cadastrar Novo EPI",
        "✏️ Editar / Excluir EPI",
    ])

    epis = _buscar_tabela("epis")
    lotes_inv = _buscar_tabela("inventario_epi")
    saldos_epis = _calcular_saldos_epis(lotes_inv)

    with tab1:
        col_t, col_b = st.columns([4, 1])
        with col_t:
            st.subheader("EPIs Cadastrados")
        with col_b:
            if st.button("🔄 Atualizar", key="btn_atualizar_epis", use_container_width=True):
                _limpar_cache_epis()
                st.rerun()

        if epis:
            linhas = []
            for e in epis:
                eid = str(e.get("id") or "").strip()
                dur_val = (
                    e.get("durabilidade_dias")
                    if e.get("durabilidade_dias") is not None
                    else e.get("durabilidade")
                )
                fin_raw = (
                    e.get("tipo_aplicacao")
                    or e.get("classificacao_epi")
                    or e.get("modelo_recibo")
                    or e.get("aplicacao_finalidade")
                    or e.get("finalidade")
                    or e.get("aplicacao")
                    or "USO GERAL"
                )
                linhas.append({
                    "Código SKU": str(e.get("codigo_sku") or e.get("sku") or "—").strip().upper(),
                    "Descrição do EPI": str(
                        e.get("descricao") or e.get("nome_epi") or e.get("nome") or "—"
                    ).strip().upper(),
                    "Modelo": str(e.get("modelo") or "—").strip().upper(),
                    "CA": str(e.get("numero_ca") or e.get("ca") or "—").strip().upper(),
                    "Validade CA": _formatar_data_br(e.get("data_validade_ca") or e.get("validade_ca")),
                    "Durabilidade (dias)": int(dur_val) if dur_val is not None else 180,
                    "Aplicação / Finalidade": _normalizar_finalidade_epi(str(fin_raw)),
                    "Categoria": str(e.get("categoria") or "—").strip().upper(),
                    "Estoque Mínimo": int(e.get("estoque_minimo") or 0),
                    "Saldo Inventário": saldos_epis.get(eid, 0),
                })
            st.dataframe(pd.DataFrame(linhas), use_container_width=True, hide_index=True)
        else:
            st.info("Nenhum EPI cadastrado.")

    with tab2:
        st.subheader("Cadastrar Novo EPI")
        with st.form("form_novo_epi", clear_on_submit=True):
            c1, c2, c3 = st.columns(3)
            with c1:
                codigo_sku = st.text_input("Código SKU *", placeholder="EX: EPI-LUVA-001")
            with c2:
                modelo = st.text_input("Modelo", placeholder="EX: NITRÍLICA FORRADA")
            with c3:
                durabilidade_dias = st.number_input(
                    "Durabilidade (dias) *",
                    min_value=1,
                    value=180,
                    step=1,
                )

            c4, c5, c6 = st.columns(3)
            with c4:
                descricao_epi = st.text_input("Descrição do EPI *", placeholder="EX: LUVA DE SEGURANÇA")
            with c5:
                numero_ca = st.text_input("Número do CA *", placeholder="EX: 278")
            with c6:
                quantidade_inicial = st.number_input(
                    "Quantidade Inicial (alimenta Inventário)",
                    min_value=0,
                    value=0,
                    step=1,
                )

            c7, c8, c9 = st.columns(3)
            with c7:
                categoria = st.text_input("Categoria", placeholder="EX: PROTEÇÃO DOS PÉS, MÃOS, OLHOS")
            with c8:
                validade_ca = st.date_input(
                    "Validade do CA *",
                    value=date.today(),
                    min_value=DATA_MIN_CALENDARIO,
                    max_value=DATA_MAX_CALENDARIO,
                    format="DD/MM/YYYY",
                )
            with c9:
                estoque_minimo = st.number_input(
                    "Estoque Mínimo",
                    min_value=0,
                    value=5,
                    step=1,
                )

            aplicacao_finalidade = st.selectbox(
                "Aplicação / Finalidade *",
                options=list(OPCOES_FINALIDADE_EPI),
                format_func=_rotulo_finalidade_epi,
            )

            if st.form_submit_button("💾 Salvar EPI"):
                sku_limpo = codigo_sku.strip().upper()
                desc_limpa = descricao_epi.strip().upper()
                ca_limpo = numero_ca.strip().upper()
                finalidade_limpa = _normalizar_finalidade_epi(aplicacao_finalidade)

                if not sku_limpo or not desc_limpa or not ca_limpo or not finalidade_limpa:
                    st.warning(
                        "Preencha todos os campos obrigatórios: Código SKU, Descrição do EPI, Número do CA, Validade do CA e Aplicação / Finalidade."
                    )
                else:
                    try:
                        payload_epi = _montar_payload_epi(
                            sku_limpo=sku_limpo,
                            desc_limpa=desc_limpa,
                            modelo_limpo=modelo.strip().upper(),
                            ca_limpo=ca_limpo,
                            validade_ca=validade_ca,
                            durabilidade_dias=int(durabilidade_dias),
                            finalidade_limpa=finalidade_limpa,
                            categoria_limpa=categoria.strip().upper(),
                            estoque_minimo=int(estoque_minimo),
                        )
                        res_epi = _inserir_com_fallback(
                            supabase,
                            "epis",
                            payload_epi,
                            protegidas={"codigo_sku", "descricao", "numero_ca", "durabilidade_dias", "aplicacao_finalidade"},
                        )

                        epi_id = None
                        if res_epi and getattr(res_epi, "data", None):
                            epi_id = res_epi.data[0].get("id")

                        if int(quantidade_inicial) > 0 and epi_id is not None:
                            payload_inv = {
                                "epi_id": epi_id,
                                "tipo_item": "EPI",
                                "codigo_lote": f"INICIAL-{sku_limpo}",
                                "quantidade_disponivel": int(quantidade_inicial),
                                "data_entrada": str(date.today()),
                                "observacoes": f"SALDO INICIAL NO CADASTRO DO EPI - {finalidade_limpa}",
                            }
                            _inserir_com_fallback(
                                supabase,
                                "inventario_epi",
                                payload_inv,
                                protegidas={"epi_id", "quantidade_disponivel"},
                            )

                        st.session_state[CHAVE_MSG_EPI] = {
                            "tipo": "success",
                            "texto": f"EPI '{desc_limpa}' ({sku_limpo}) SALVO COMO {finalidade_limpa}!",
                        }
                        _limpar_cache_epis()
                        st.rerun()
                    except Exception as err:
                        st.error(f"Erro ao salvar EPI no Supabase: {err}")

    with tab3:
        st.subheader("Editar ou Excluir EPI")
        if not epis:
            st.info("Nenhum EPI cadastrado para editar ou excluir.")
        else:
            mapa_epis = {}
            opcoes_ids = []
            for idx_e, e in enumerate(epis):
                eid_raw = e.get("id")
                if eid_raw is None:
                    continue
                chave_e = str(eid_raw)
                mapa_epis[chave_e] = e
                opcoes_ids.append(chave_e)

            def _fmt_epi(chave: str) -> str:
                obj = mapa_epis.get(chave, {})
                sku = str(obj.get("codigo_sku") or obj.get("sku") or "—").strip().upper()
                desc = str(obj.get("descricao") or obj.get("nome_epi") or obj.get("nome") or "EPI").strip().upper()
                ca = str(obj.get("numero_ca") or obj.get("ca") or "—").strip().upper()
                sld = saldos_epis.get(chave, 0)
                return f"{desc} — SKU {sku} | CA {ca} (Saldo: {sld})"

            epi_sel_chave = st.selectbox(
                "Selecione o EPI",
                options=opcoes_ids,
                format_func=_fmt_epi,
                key="select_epi_editar_excluir",
            )
            epi_atual = mapa_epis.get(epi_sel_chave, {})
            saldo_atual = saldos_epis.get(epi_sel_chave, 0)

            if saldo_atual > 0:
                st.warning(f"{MSG_BLOQUEIO_SALDO} (Saldo atual no inventário: {saldo_atual}).")
            else:
                dur_ini = (
                    epi_atual.get("durabilidade_dias")
                    if epi_atual.get("durabilidade_dias") is not None
                    else epi_atual.get("durabilidade")
                )
                fin_ini = _normalizar_finalidade_epi(
                    str(
                        epi_atual.get("tipo_aplicacao")
                        or epi_atual.get("classificacao_epi")
                        or epi_atual.get("modelo_recibo")
                        or epi_atual.get("aplicacao_finalidade")
                        or epi_atual.get("finalidade")
                        or epi_atual.get("aplicacao")
                        or "USO GERAL"
                    )
                )
                dt_ca_ini = _parse_data(epi_atual.get("data_validade_ca") or epi_atual.get("validade_ca")) or date.today()

                with st.form(f"form_editar_epi_{epi_sel_chave}"):
                    c1, c2, c3 = st.columns(3)
                    with c1:
                        ed_sku = st.text_input(
                            "Código SKU *",
                            value=str(epi_atual.get("codigo_sku") or epi_atual.get("sku") or "").strip().upper(),
                            key=f"ed_epi_sku_{epi_sel_chave}",
                        )
                    with c2:
                        ed_modelo = st.text_input(
                            "Modelo",
                            value=str(epi_atual.get("modelo") or "").strip().upper(),
                            key=f"ed_epi_mod_{epi_sel_chave}",
                        )
                    with c3:
                        ed_dur = st.number_input(
                            "Durabilidade (dias) *",
                            min_value=1,
                            value=max(1, int(dur_ini)) if dur_ini is not None else 180,
                            step=1,
                            key=f"ed_epi_dur_{epi_sel_chave}",
                        )

                    c4, c5, c6 = st.columns(3)
                    with c4:
                        ed_desc = st.text_input(
                            "Descrição do EPI *",
                            value=str(
                                epi_atual.get("descricao") or epi_atual.get("nome_epi") or epi_atual.get("nome") or ""
                            ).strip().upper(),
                            key=f"ed_epi_desc_{epi_sel_chave}",
                        )
                    with c5:
                        ed_ca = st.text_input(
                            "Número do CA *",
                            value=str(epi_atual.get("numero_ca") or epi_atual.get("ca") or "").strip().upper(),
                            key=f"ed_epi_ca_{epi_sel_chave}",
                        )
                    with c6:
                        ed_est_min = st.number_input(
                            "Estoque Mínimo",
                            min_value=0,
                            value=max(0, int(epi_atual.get("estoque_minimo") or 0)),
                            step=1,
                            key=f"ed_epi_estmin_{epi_sel_chave}",
                        )

                    c7, c8 = st.columns(2)
                    with c7:
                        ed_cat = st.text_input(
                            "Categoria",
                            value=str(epi_atual.get("categoria") or "").strip().upper(),
                            key=f"ed_epi_cat_{epi_sel_chave}",
                        )
                    with c8:
                        ed_val_ca = st.date_input(
                            "Validade do CA *",
                            value=dt_ca_ini,
                            min_value=DATA_MIN_CALENDARIO,
                            max_value=DATA_MAX_CALENDARIO,
                            format="DD/MM/YYYY",
                            key=f"ed_epi_valca_{epi_sel_chave}",
                        )

                    idx_fin = list(OPCOES_FINALIDADE_EPI).index(fin_ini) if fin_ini in OPCOES_FINALIDADE_EPI else 0
                    ed_fin = st.selectbox(
                        "Aplicação / Finalidade *",
                        options=list(OPCOES_FINALIDADE_EPI),
                        index=idx_fin,
                        format_func=_rotulo_finalidade_epi,
                        key=f"ed_epi_fin_{epi_sel_chave}",
                    )

                    col_sal, col_exc = st.columns(2)
                    salvar_ed = col_sal.form_submit_button("💾 Salvar Alterações", type="primary", use_container_width=True)
                    excluir_ed = col_exc.form_submit_button("🗑️ Excluir EPI", use_container_width=True)

                if salvar_ed:
                    # Revalida saldo em tempo real antes de gravar
                    lotes_fresh = _buscar_tabela("inventario_epi")
                    if _calcular_saldos_epis(lotes_fresh).get(epi_sel_chave, 0) > 0:
                        st.session_state[CHAVE_MSG_EPI] = {"tipo": "warning", "texto": MSG_BLOQUEIO_SALDO}
                        st.rerun()

                    sku_l = ed_sku.strip().upper()
                    desc_l = ed_desc.strip().upper()
                    ca_l = ed_ca.strip().upper()
                    fin_l = _normalizar_finalidade_epi(ed_fin)

                    if not sku_l or not desc_l or not ca_l:
                        st.warning("Preencha todos os campos obrigatórios: Código SKU, Descrição do EPI e Número do CA.")
                    else:
                        try:
                            payload_upd = _montar_payload_epi(
                                sku_limpo=sku_l,
                                desc_limpa=desc_l,
                                modelo_limpo=ed_modelo.strip().upper(),
                                ca_limpo=ca_l,
                                validade_ca=ed_val_ca,
                                durabilidade_dias=int(ed_dur),
                                finalidade_limpa=fin_l,
                                categoria_limpa=ed_cat.strip().upper(),
                                estoque_minimo=int(ed_est_min),
                            )
                            _atualizar_com_fallback(
                                supabase,
                                "epis",
                                epi_atual.get("id"),
                                payload_upd,
                                protegidas={"codigo_sku", "descricao", "numero_ca", "durabilidade_dias", "aplicacao_finalidade"},
                            )
                            st.session_state[CHAVE_MSG_EPI] = {
                                "tipo": "success",
                                "texto": f"EPI '{desc_l}' ({sku_l}) ATUALIZADO COM SUCESSO!",
                            }
                            _limpar_cache_epis()
                            st.rerun()
                        except Exception as err:
                            st.error(f"Erro ao atualizar EPI: {err}")

                if excluir_ed:
                    lotes_fresh = _buscar_tabela("inventario_epi")
                    if _calcular_saldos_epis(lotes_fresh).get(epi_sel_chave, 0) > 0:
                        st.session_state[CHAVE_MSG_EPI] = {"tipo": "warning", "texto": MSG_BLOQUEIO_SALDO}
                        st.rerun()

                    try:
                        # Remove lotes zerados associados ao EPI antes de excluir o cadastro
                        supabase.table("inventario_epi").delete().eq("epi_id", epi_atual.get("id")).execute()
                        res_del = supabase.table("epis").delete().eq("id", epi_atual.get("id")).execute()
                        if getattr(res_del, "data", None) is not None and len(res_del.data) == 0:
                            raise RuntimeError("Nenhum registro excluído em 'epis' (verifique políticas RLS).")
                        st.session_state[CHAVE_MSG_EPI] = {
                            "tipo": "success",
                            "texto": "EPI EXCLUÍDO COM SUCESSO!",
                        }
                        _limpar_cache_epis()
                        st.rerun()
                    except Exception as err:
                        st.error(f"Erro ao excluir EPI: {err}")


render_epis = render_epis
