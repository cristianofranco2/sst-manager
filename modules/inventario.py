from datetime import date, datetime
import re
import pandas as pd
import streamlit as st

from database import get_supabase
from ui_components import render_cabecalho_modulo

DATA_MIN_CALENDARIO = date(1900, 1, 1)
DATA_MAX_CALENDARIO = date(2100, 12, 31)
CHAVE_MSG_INVENTARIO = "msg_feedback_inventario"

COLUNAS_QTD_CANDIDATAS = ("quantidade_disponivel", "quantidade", "saldo", "qtd_disponivel", "qtd")


@st.cache_data(ttl=5, show_spinner=False)
def _buscar_tabela(nome_tabela: str) -> list[dict]:
    supabase = get_supabase()
    try:
        res = supabase.table(nome_tabela).select("*").execute()
        return res.data or []
    except Exception:
        return []


def _limpar_cache_inventario() -> None:
    st.cache_data.clear()


def _normalizar_texto(valor) -> str:
    return " ".join(str(valor or "").strip().lower().split())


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
    if dt:
        return dt.strftime("%d/%m/%Y")
    texto = str(valor or "").strip()
    return texto if texto else "—"


def _obter_qtd_lote(lote: dict) -> int:
    for col in COLUNAS_QTD_CANDIDATAS:
        if col in lote and lote[col] is not None:
            try:
                return int(float(lote[col]))
            except Exception:
                continue
    return 0


def _resolver_item_lote(
    lote: dict,
    mapa_epis: dict[str, dict],
    mapa_uniformes: dict[str, dict],
) -> tuple[str, str, dict]:
    """
    Retorna (categoria_rotulo, chave_unica_item, dicionario_item).
    """
    tipo_item_raw = _normalizar_texto(lote.get("tipo_item") or lote.get("categoria") or "")
    uid = str(lote.get("uniforme_id") or "").strip()
    eid = str(lote.get("epi_id") or "").strip()
    iid = str(lote.get("item_id") or "").strip()

    if tipo_item_raw in ("uniforme", "uniformes"):
        alvo_u = uid or iid
        if alvo_u and alvo_u in mapa_uniformes:
            return "UNIFORME", f"UNIFORME::{alvo_u}", mapa_uniformes[alvo_u]

    if uid and uid in mapa_uniformes:
        return "UNIFORME", f"UNIFORME::{uid}", mapa_uniformes[uid]

    if eid and eid in mapa_epis:
        return "EPI", f"EPI::{eid}", mapa_epis[eid]

    if iid and iid in mapa_uniformes and not eid:
        return "UNIFORME", f"UNIFORME::{iid}", mapa_uniformes[iid]

    if iid and iid in mapa_epis:
        return "EPI", f"EPI::{iid}", mapa_epis[iid]

    if eid:
        return "EPI", f"EPI::{eid}", {"id": eid}
    if uid:
        return "UNIFORME", f"UNIFORME::{uid}", {"id": uid}
    if iid:
        rot = "UNIFORME" if "unif" in tipo_item_raw else "EPI"
        return rot, f"{rot}::{iid}", {"id": iid}

    return "EPI", f"LOTE::{lote.get('id')}", {}


def _chave_agrupamento_item(categoria: str, chave_item: str, item: dict) -> tuple:
    sku = _normalizar_texto(item.get("codigo_sku") or item.get("sku") or "")
    if categoria == "UNIFORME":
        ref_extra = _normalizar_texto(
            " | ".join(
                str(x or "").strip()
                for x in (item.get("tipo"), item.get("tamanho"), item.get("cor"))
                if str(x or "").strip()
            )
        )
        val_norm = ""
    else:
        ref_extra = _normalizar_texto(item.get("numero_ca") or item.get("ca") or item.get("codigo_ca") or "")
        dt_val = _parse_data(item.get("data_validade_ca") or item.get("validade_ca"))
        val_norm = dt_val.strftime("%Y-%m-%d") if dt_val else _normalizar_texto(
            item.get("data_validade_ca") or item.get("validade_ca") or ""
        )
    return (categoria, chave_item, sku, ref_extra, val_norm)


def _extrair_coluna_pgrst204(msg: str) -> str | None:
    match = re.search(r"Could not find the '([^']+)' column", msg)
    if match:
        return match.group(1).strip()
    match_alt = re.search(r"column ['\"]([^'\"]+)['\"]", msg)
    if match_alt:
        return match_alt.group(1).strip()
    return None


def _inserir_inventario_com_fallback(supabase, payload: dict):
    dados = _para_maiusculo(dict(payload))
    for _ in range(25):
        try:
            res = supabase.table("inventario_epi").insert(dados).execute()
            return res
        except Exception as e:
            msg = str(e)
            col_invalida = _extrair_coluna_pgrst204(msg)
            if col_invalida and col_invalida in dados and col_invalida not in ("epi_id", "uniforme_id", "item_id"):
                dados.pop(col_invalida)
                continue
            raise
    return supabase.table("inventario_epi").insert(dados).execute()


def _atualizar_saldo_lote_com_fallback(supabase, lote_id, novo_saldo: int, lote_atual: dict, motivo: str):
    colunas_presentes = [c for c in COLUNAS_QTD_CANDIDATAS if c in lote_atual]
    candidatas_ordenacao = colunas_presentes + [c for c in COLUNAS_QTD_CANDIDATAS if c not in colunas_presentes]

    ultimo_erro = None
    for col_saldo in candidatas_ordenacao:
        payload_update: dict = {col_saldo: int(novo_saldo)}
        if motivo:
            obs_ant = str(lote_atual.get("observacoes") or "").strip().upper()
            novo_obs = f"AJUSTE: {motivo}"
            payload_update["observacoes"] = f"{obs_ant} | {novo_obs}" if obs_ant else novo_obs

        dados = _para_maiusculo(dict(payload_update))
        for _ in range(15):
            try:
                res = supabase.table("inventario_epi").update(dados).eq("id", lote_id).execute()
                linhas_afetadas = getattr(res, "data", None) or []
                if len(linhas_afetadas) > 0:
                    return res
                raise RuntimeError(
                    "O Supabase não retornou nenhuma linha alterada ao executar o UPDATE em 'inventario_epi'. "
                    "Verifique se há política RLS permitindo UPDATE na tabela 'inventario_epi' e se o ID existe."
                )
            except Exception as e:
                ultimo_erro = e
                col_invalida = _extrair_coluna_pgrst204(str(e))
                if col_invalida and col_invalida in dados:
                    if col_invalida == col_saldo:
                        break
                    dados.pop(col_invalida)
                    continue
                raise

    if ultimo_erro:
        raise ultimo_erro
    raise RuntimeError("Não foi possível identificar a coluna de saldo em inventario_epi.")


def _exibir_mensagem_pendente() -> None:
    msg_info = st.session_state.pop(CHAVE_MSG_INVENTARIO, None)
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


def render_inventario() -> None:
    render_cabecalho_modulo("📦 Cadastro de Inventário")
    _exibir_mensagem_pendente()

    try:
        supabase = get_supabase()
    except Exception as e:
        st.error(f"Erro ao conectar com o Supabase: {e}")
        return

    epis = _buscar_tabela("epis")
    uniformes = _buscar_tabela("uniformes")
    lotes = _buscar_tabela("inventario_epi")

    mapa_epis = {str(e.get("id") or "").strip(): e for e in epis if e.get("id") is not None}
    mapa_uniformes = {str(u.get("id") or "").strip(): u for u in uniformes if u.get("id") is not None}

    saldos_por_chave: dict[str, int] = {}
    qtd_registros_por_chave: dict[str, int] = {}
    for lote in lotes:
        cat_l, chave_l, _ = _resolver_item_lote(lote, mapa_epis, mapa_uniformes)
        if not chave_l:
            continue
        qtd = _obter_qtd_lote(lote)
        saldos_por_chave[chave_l] = saldos_por_chave.get(chave_l, 0) + qtd
        qtd_registros_por_chave[chave_l] = qtd_registros_por_chave.get(chave_l, 0) + 1

    tab1, tab2, tab3 = st.tabs([
        "📦 Estoque / Lotes no Inventário",
        "➕ Entrada no Inventário",
        "🔧 Ajuste de Saldo",
    ])

    with tab1:
        col_t, col_b = st.columns([4, 1])
        with col_t:
            st.subheader("📊 Saldo Atual de EPIs e Uniformes (Agrupado por SKU, Referência/CA e Validade)")
        with col_b:
            if st.button("🔄 Atualizar", key="btn_atualizar_inv", use_container_width=True):
                _limpar_cache_inventario()
                st.rerun()

        catalogo_combinado: list[tuple[str, str, dict]] = []
        for e in epis:
            eid = str(e.get("id") or "").strip()
            if eid:
                catalogo_combinado.append(("EPI", f"EPI::{eid}", e))
        for u in uniformes:
            uid = str(u.get("id") or "").strip()
            if uid:
                catalogo_combinado.append(("UNIFORME", f"UNIFORME::{uid}", u))

        if catalogo_combinado:
            agrupados: dict[tuple, dict] = {}
            for categoria, chave_item, item in catalogo_combinado:
                chave_grp = _chave_agrupamento_item(categoria, chave_item, item)
                sku_disp = str(item.get("codigo_sku") or item.get("sku") or "—").strip().upper()
                desc_disp = str(
                    item.get("descricao") or item.get("nome_epi") or item.get("nome") or "—"
                ).strip().upper()

                if categoria == "UNIFORME":
                    partes_u = [
                        str(x or "").strip().upper()
                        for x in (item.get("tipo"), item.get("tamanho"), item.get("cor"))
                        if str(x or "").strip()
                    ]
                    ca_ref_disp = " / ".join(partes_u) if partes_u else "UNIFORME"
                    val_disp = "—"
                else:
                    ca_ref_disp = str(
                        item.get("numero_ca") or item.get("ca") or item.get("codigo_ca") or "—"
                    ).strip().upper()
                    val_disp = _formatar_data_br(item.get("data_validade_ca") or item.get("validade_ca"))

                saldo_item = saldos_por_chave.get(chave_item, 0)
                regs_item = qtd_registros_por_chave.get(chave_item, 0)

                if chave_grp not in agrupados:
                    agrupados[chave_grp] = {
                        "Categoria": categoria,
                        "SKU": sku_disp,
                        "Item": desc_disp,
                        "CA / Detalhes": ca_ref_disp,
                        "Validade": val_disp,
                        "Saldo Total": saldo_item,
                        "Qtd. Registros": regs_item,
                    }
                else:
                    agrupados[chave_grp]["Saldo Total"] += saldo_item
                    agrupados[chave_grp]["Qtd. Registros"] += regs_item

            st.dataframe(
                pd.DataFrame(list(agrupados.values())),
                use_container_width=True,
                hide_index=True,
            )
        else:
            st.info("Nenhum EPI ou uniforme cadastrado no catálogo.")

        with st.expander("Ver lançamentos individuais (lotes / entradas)"):
            if lotes:
                linhas_lotes = []
                for lote in lotes:
                    cat_l, _, item_l = _resolver_item_lote(lote, mapa_epis, mapa_uniformes)
                    sku = str(item_l.get("codigo_sku") or item_l.get("sku") or "—").strip().upper()
                    desc = str(
                        item_l.get("descricao") or item_l.get("nome_epi") or item_l.get("nome") or "—"
                    ).strip().upper()
                    if cat_l == "UNIFORME":
                        partes_u = [
                            str(x or "").strip().upper()
                            for x in (item_l.get("tipo"), item_l.get("tamanho"), item_l.get("cor"))
                            if str(x or "").strip()
                        ]
                        ref_l = " / ".join(partes_u) if partes_u else "UNIFORME"
                    else:
                        ref_l = str(item_l.get("numero_ca") or item_l.get("ca") or "—").strip().upper()
                    linhas_lotes.append({
                        "Categoria": cat_l,
                        "SKU": sku,
                        "Item": desc,
                        "CA / Detalhes": ref_l,
                        "Lote": str(lote.get("codigo_lote") or "—").strip().upper(),
                        "Quantidade": _obter_qtd_lote(lote),
                        "Data Entrada": _formatar_data_br(lote.get("data_entrada") or lote.get("created_at")),
                        "Observações": str(lote.get("observacoes") or "—").strip().upper(),
                    })
                st.dataframe(pd.DataFrame(linhas_lotes), use_container_width=True, hide_index=True)
            else:
                st.info("Nenhum lançamento individual encontrado no inventário.")

    with tab2:
        st.subheader("➕ Entrada no Inventário (Compras / Reposição de EPIs e Uniformes)")
        opcoes_itens: list[tuple[str, str, str]] = []
        for e in epis:
            eid = str(e.get("id") or "").strip()
            if not eid:
                continue
            sku = str(e.get("codigo_sku") or e.get("sku") or "—").strip().upper()
            desc = str(e.get("descricao") or e.get("nome_epi") or e.get("nome") or "EPI").strip().upper()
            ca = str(e.get("numero_ca") or e.get("ca") or "—").strip().upper()
            val = _formatar_data_br(e.get("data_validade_ca") or e.get("validade_ca"))
            chave_op = f"EPI::{eid}"
            opcoes_itens.append((chave_op, f"[EPI] {desc} — SKU {sku} | CA {ca} | VAL. {val}", eid))

        for u in uniformes:
            uid = str(u.get("id") or "").strip()
            if not uid:
                continue
            sku = str(u.get("codigo_sku") or u.get("sku") or "—").strip().upper()
            desc = str(u.get("descricao") or u.get("nome") or "UNIFORME").strip().upper()
            tam = str(u.get("tamanho") or "—").strip().upper()
            cor = str(u.get("cor") or "—").strip().upper()
            chave_op = f"UNIFORME::{uid}"
            opcoes_itens.append((chave_op, f"[UNIFORME] {desc} ({tam} • {cor}) — SKU {sku}", uid))

        if not opcoes_itens:
            st.info("Cadastre um EPI ou uniforme antes de lançar entradas no inventário.")
        else:
            mapa_opcoes = {o[0]: o for o in opcoes_itens}
            with st.form("form_entrada_inventario", clear_on_submit=True):
                c1, c2, c3 = st.columns(3)
                with c1:
                    item_sel_chave = st.selectbox(
                        "Selecione o EPI ou Uniforme *",
                        options=[o[0] for o in opcoes_itens],
                        format_func=lambda k: mapa_opcoes[k][1],
                    )
                with c2:
                    quantidade_entrada = st.number_input("Quantidade *", min_value=1, value=1, step=1)
                with c3:
                    data_entrada = st.date_input(
                        "Data de Entrada",
                        value=date.today(),
                        min_value=DATA_MIN_CALENDARIO,
                        max_value=DATA_MAX_CALENDARIO,
                        format="DD/MM/YYYY",
                    )

                e1, e2 = st.columns(2)
                with e1:
                    codigo_lote = st.text_input("Código do Lote / Compra", placeholder="EX: LOTE-2026-11")
                with e2:
                    observacoes_entrada = st.text_input("Observações", placeholder="EX: NOTA FISCAL / REPOSIÇÃO")

                if st.form_submit_button("💾 Registrar Entrada"):
                    try:
                        cat_sel, id_sel = item_sel_chave.split("::", 1)
                        payload = {
                            "tipo_item": cat_sel,
                            "item_id": id_sel,
                            "codigo_lote": (codigo_lote.strip() or f"ENT-{data_entrada.strftime('%Y%m%d')}").upper(),
                            "quantidade_disponivel": int(quantidade_entrada),
                            "quantidade": int(quantidade_entrada),
                            "data_entrada": str(data_entrada),
                            "observacoes": observacoes_entrada.strip().upper(),
                        }
                        if cat_sel == "EPI":
                            payload["epi_id"] = id_sel
                        else:
                            payload["uniforme_id"] = id_sel

                        _inserir_inventario_com_fallback(supabase, payload)
                        st.session_state[CHAVE_MSG_INVENTARIO] = {
                            "tipo": "success",
                            "texto": f"ENTRADA DE {int(quantidade_entrada)} UN. ({cat_sel}) REGISTRADA NO INVENTÁRIO!",
                        }
                        _limpar_cache_inventario()
                        st.rerun()
                    except Exception as err:
                        st.error(f"Erro ao registrar entrada no inventário: {err}")

    with tab3:
        st.subheader("🔧 Ajuste de Saldo")
        if not lotes:
            st.info("Nenhum lote disponível no inventário para ajuste.")
        else:
            opcoes_lotes = []
            mapa_lotes = {}
            for idx_l, lote in enumerate(lotes):
                lid = lote.get("id")
                if lid is None:
                    continue
                chave_lote = str(lid)
                mapa_lotes[chave_lote] = lote
                cat_l, _, item_l = _resolver_item_lote(lote, mapa_epis, mapa_uniformes)
                desc = str(
                    item_l.get("descricao") or item_l.get("nome_epi") or item_l.get("nome") or "ITEM"
                ).strip().upper()
                lote_cod = str(lote.get("codigo_lote") or f"LOTE-{idx_l + 1}").strip().upper()
                saldo_atual = _obter_qtd_lote(lote)
                opcoes_lotes.append((chave_lote, f"[{cat_l}] {desc} — {lote_cod} (SALDO ATUAL: {saldo_atual})"))

            lote_sel_chave = st.selectbox(
                "Selecione o Lote",
                options=[o[0] for o in opcoes_lotes],
                format_func=lambda k: dict(opcoes_lotes).get(k, k),
                key="select_lote_ajuste_saldo",
            )
            lote_atual = mapa_lotes.get(lote_sel_chave, {})
            saldo_vigente = max(0, _obter_qtd_lote(lote_atual))

            with st.form(f"form_ajuste_saldo_inventario_{lote_sel_chave}"):
                novo_saldo = st.number_input(
                    "Novo Saldo Disponível",
                    min_value=0,
                    value=saldo_vigente,
                    step=1,
                    key=f"num_novo_saldo_{lote_sel_chave}",
                )
                motivo_ajuste = st.text_input(
                    "Motivo do Ajuste",
                    placeholder="EX: INVENTÁRIO FÍSICO / AVARIA",
                    key=f"txt_motivo_ajuste_{lote_sel_chave}",
                )

                if st.form_submit_button("✅ Salvar Ajuste"):
                    try:
                        id_real = lote_atual.get("id")
                        _atualizar_saldo_lote_com_fallback(
                            supabase=supabase,
                            lote_id=id_real,
                            novo_saldo=int(novo_saldo),
                            lote_atual=lote_atual,
                            motivo=motivo_ajuste.strip().upper(),
                        )
                        st.session_state[CHAVE_MSG_INVENTARIO] = {
                            "tipo": "success",
                            "texto": f"SALDO DO LOTE ATUALIZADO PARA {int(novo_saldo)} UN.!",
                        }
                        _limpar_cache_inventario()
                        st.rerun()
                    except Exception as err:
                        st.error(f"Erro ao ajustar saldo: {err}")


render_inventario = render_inventario
