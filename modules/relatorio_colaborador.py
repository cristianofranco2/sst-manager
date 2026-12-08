from datetime import date, datetime, timedelta
import ast
import io
import json
import os
import re
import unicodedata
import zlib
from zoneinfo import ZoneInfo
import pandas as pd
import streamlit as st

try:
    from PIL import Image
except Exception:
    Image = None

from database import get_supabase
from ui_components import render_cabecalho_modulo

COLUNAS_QTD_INVENTARIO = ("quantidade_disponivel", "quantidade", "saldo", "qtd_disponivel", "qtd")
CAMINHOS_LOGO_CANDIDATOS = (
    "Logo.png",
    "logo.png",
    "assets/Logo.png",
    "assets/logo.png",
    "images/Logo.png",
    "images/logo.png",
)

MESES_PT = {
    1: "janeiro",
    2: "fevereiro",
    3: "marco",
    4: "abril",
    5: "maio",
    6: "junho",
    7: "julho",
    8: "agosto",
    9: "setembro",
    10: "outubro",
    11: "novembro",
    12: "dezembro",
}

# Larguras relativas (em 1/1000 em) da fonte padrão Helvetica no PDF
_HELVETICA_WIDTHS: dict[int, int] = {
    32: 278, 33: 278, 34: 355, 35: 556, 36: 556, 37: 889, 38: 667, 39: 191,
    40: 333, 41: 333, 42: 389, 43: 584, 44: 278, 45: 333, 46: 278, 47: 278,
    48: 556, 49: 556, 50: 556, 51: 556, 52: 556, 53: 556, 54: 556, 55: 556,
    56: 556, 57: 556, 58: 278, 59: 278, 60: 584, 61: 584, 62: 584, 63: 556,
    64: 1015, 65: 667, 66: 667, 67: 722, 68: 722, 69: 667, 70: 611, 71: 778,
    72: 722, 73: 278, 74: 500, 75: 667, 76: 556, 77: 833, 78: 722, 79: 778,
    80: 667, 81: 778, 82: 722, 83: 667, 84: 611, 85: 722, 86: 667, 87: 944,
    88: 667, 89: 667, 90: 611, 91: 278, 92: 278, 93: 278, 94: 469, 95: 556,
    96: 222, 97: 556, 98: 556, 99: 500, 100: 556, 101: 556, 102: 278, 103: 556,
    104: 556, 105: 222, 106: 222, 107: 500, 108: 222, 109: 833, 110: 556, 111: 556,
    112: 556, 113: 556, 114: 333, 115: 500, 116: 278, 117: 556, 118: 500, 119: 722,
    120: 500, 121: 500, 122: 500, 123: 334, 124: 260, 125: 334, 126: 584,
}


@st.cache_data(ttl=5, show_spinner=False)
def _buscar_tabela(nome_tabela: str) -> list[dict]:
    supabase = get_supabase()
    try:
        res = supabase.table(nome_tabela).select("*").execute()
        return res.data or []
    except Exception:
        return []


def _limpar_cache() -> None:
    st.cache_data.clear()


def _normalizar(valor) -> str:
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
    return dt.strftime("%d/%m/%Y") if dt else "—"


def _obter_qtd_lote(lote: dict) -> int:
    for col in COLUNAS_QTD_INVENTARIO:
        if col in lote and lote[col] is not None:
            try:
                return int(float(lote[col]))
            except Exception:
                continue
    return 0


def _indicador_vencimento(data_venc_raw, hoje: date | None = None) -> tuple[str, str]:
    ref_hoje = hoje or date.today()
    dt_venc = _parse_data(data_venc_raw)
    if dt_venc is None:
        return "🔴", "PENDENTE"

    dias_restantes = (dt_venc - ref_hoje).days
    if dias_restantes < 0:
        return "🔴", f"VENCIDO ({abs(dias_restantes)} DIAS)"
    if dias_restantes <= 10:
        return "🟠", f"VENCE EM {dias_restantes} DIAS"
    if dias_restantes <= 20:
        return "🟡", f"VENCE EM {dias_restantes} DIAS"
    return "🟢", "EM DIA"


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


def _executar_insert_fallback(supabase, tabela: str, payload: dict, obrigatorias: set[str]):
    dados = _para_maiusculo(dict(payload))
    for _ in range(25):
        try:
            return supabase.table(tabela).insert(dados).execute()
        except Exception as e:
            col = _extrair_coluna_pgrst204(str(e))
            if col and col in dados and col not in obrigatorias:
                dados.pop(col)
                continue
            raise
    return supabase.table(tabela).insert(dados).execute()


def _lote_pertence_ao_item(lote: dict, categoria_item: str, item_id: str) -> bool:
    alvo_id = str(item_id or "").strip()
    if not alvo_id:
        return False
    cat = _normalizar(categoria_item)
    tipo_l = _normalizar(lote.get("tipo_item") or lote.get("categoria") or "")
    eid = str(lote.get("epi_id") or "").strip()
    uid = str(lote.get("uniforme_id") or "").strip()

    if cat in ("uniforme", "uniformes"):
        return uid == alvo_id

    return eid == alvo_id and not uid and tipo_l not in ("uniforme", "uniformes")


def _saldo_disponivel_item(inventario: list[dict], categoria_item: str, item_id: str) -> int:
    return sum(
        max(0, _obter_qtd_lote(inv))
        for inv in inventario
        if inv.get("id") is not None and _lote_pertence_ao_item(inv, categoria_item, item_id)
    )


def _consumir_inventario_item(
    supabase, inventario: list[dict], categoria_item: str, item_id, qtd_consumir: int
) -> tuple[bool, str, int | None]:
    id_alvo = str(item_id or "").strip()
    rotulo_cat = "UNIFORME" if _normalizar(categoria_item) in ("uniforme", "uniformes") else "EPI"
    if not id_alvo:
        return False, f"{rotulo_cat} SEM ID VÁLIDO NO CATÁLOGO.", None

    lotes_item = [
        inv for inv in inventario
        if inv.get("id") is not None and _lote_pertence_ao_item(inv, categoria_item, id_alvo)
    ]
    saldo_total = sum(max(0, _obter_qtd_lote(inv)) for inv in lotes_item)
    if saldo_total < int(qtd_consumir):
        return (
            False,
            f"SALDO INSUFICIENTE NO INVENTÁRIO PARA {rotulo_cat} (DISPONÍVEL: {saldo_total} UN. | SOLICITADO: {int(qtd_consumir)} UN.).",
            None,
        )

    restante = int(qtd_consumir)
    lote_principal_id = None

    for inv in lotes_item:
        if restante <= 0:
            break
        lid = inv.get("id")
        disp_atual = max(0, _obter_qtd_lote(inv))
        if disp_atual <= 0:
            continue
        baixa = min(disp_atual, restante)
        novo_saldo = disp_atual - baixa
        restante -= baixa
        if lote_principal_id is None:
            lote_principal_id = lid

        cols_presentes = [c for c in COLUNAS_QTD_INVENTARIO if c in inv]
        candidatas = cols_presentes + [c for c in COLUNAS_QTD_INVENTARIO if c not in cols_presentes]
        atualizado = False

        for col_q in candidatas:
            try:
                res = supabase.table("inventario_epi").update({col_q: int(novo_saldo)}).eq("id", lid).execute()
                if getattr(res, "data", None):
                    atualizado = True
                    break
            except Exception as e:
                if _extrair_coluna_pgrst204(str(e)) == col_q:
                    continue
                raise

        if not atualizado:
            return (
                False,
                "NÃO FOI POSSÍVEL ATUALIZAR O SALDO EM 'inventario_epi' (VERIFIQUE PERMISSÕES / RLS NO SUPABASE).",
                lote_principal_id,
            )

    return True, f"SALDO DO INVENTÁRIO ATUALIZADO (-{int(qtd_consumir)} UN.).", lote_principal_id


def _converter_para_estrutura(valor):
    if isinstance(valor, (dict, list)):
        return valor
    if isinstance(valor, str):
        texto = valor.strip()
        if not texto:
            return None
        if texto.startswith("{") or texto.startswith("["):
            for parser in (json.loads, ast.literal_eval):
                try:
                    return parser(texto)
                except Exception:
                    continue
    return valor


def _extrair_mapa_referencias(valor) -> dict[str, int | None]:
    estrutura = _converter_para_estrutura(valor)
    resultado: dict[str, int | None] = {}
    if estrutura is None:
        return resultado

    if isinstance(estrutura, dict):
        for k, v in estrutura.items():
            chave = str(k or "").strip()
            if not chave:
                continue
            qtd = None
            if isinstance(v, (int, float)):
                qtd = int(v)
            elif isinstance(v, dict):
                q_raw = v.get("quantidade") or v.get("qtd")
                if q_raw is not None:
                    try:
                        qtd = int(q_raw)
                    except Exception:
                        qtd = None
            resultado[chave] = qtd
        return resultado

    if isinstance(estrutura, list):
        for item in estrutura:
            if isinstance(item, dict):
                ref = str(
                    item.get("id")
                    or item.get("epi_id")
                    or item.get("uniforme_id")
                    or item.get("exame_id")
                    or item.get("tipo_exame_id")
                    or item.get("treinamento_id")
                    or item.get("nome")
                    or item.get("nome_treinamento")
                    or item.get("titulo")
                    or item.get("descricao")
                    or ""
                ).strip()
                if not ref:
                    continue
                q_raw = item.get("quantidade") or item.get("qtd")
                qtd = None
                if q_raw is not None:
                    try:
                        qtd = int(q_raw)
                    except Exception:
                        qtd = None
                resultado[ref] = qtd
            else:
                ref = str(item or "").strip()
                if ref:
                    resultado[ref] = None
        return resultado

    texto = str(estrutura).strip()
    if not texto:
        return resultado
    if "," in texto:
        for parte in texto.split(","):
            limpo = parte.strip().strip("'\"")
            if limpo:
                resultado[limpo] = None
        return resultado

    resultado[texto.strip("'\"")] = None
    return resultado


def _resolver_funcao_colaborador(
    colab: dict, funcoes: list[dict], cargos: list[dict]
) -> tuple[str | None, str]:
    funcao_id = str(colab.get("funcao_id") or colab.get("cargo_id") or "").strip()
    nome_direto = str(
        colab.get("funcao")
        or colab.get("funcao_nome")
        or colab.get("cargo")
        or colab.get("cargo_nome")
        or ""
    ).strip()

    origens_cargo = list(funcoes) + list(cargos)

    if funcao_id:
        for f in origens_cargo:
            if str(f.get("id") or "").strip() == funcao_id:
                nome_f = str(
                    f.get("nome")
                    or f.get("nome_funcao")
                    or f.get("nome_cargo")
                    or f.get("funcao")
                    or f.get("cargo")
                    or f.get("titulo")
                    or nome_direto
                    or "—"
                ).strip().upper()
                return funcao_id, nome_f

    if nome_direto:
        for f in origens_cargo:
            nome_f = str(
                f.get("nome")
                or f.get("nome_funcao")
                or f.get("nome_cargo")
                or f.get("funcao")
                or f.get("cargo")
                or f.get("titulo")
                or ""
            ).strip()
            if _normalizar(nome_f) == _normalizar(nome_direto):
                fid = str(f.get("id") or "").strip() or None
                return fid, nome_f.upper()
        return None, nome_direto.upper()

    return None, "—"


def _obter_requisito_funcao(
    requisitos: list[dict], funcao_id: str | None, nome_funcao: str
) -> dict | None:
    for req in requisitos:
        rid_func = str(req.get("funcao_id") or req.get("cargo_id") or "").strip()
        if funcao_id and rid_func and rid_func == funcao_id:
            return req
    if nome_funcao and nome_funcao != "—":
        alvo = _normalizar(nome_funcao)
        for req in requisitos:
            for chave in ("funcao", "funcao_nome", "nome_funcao", "cargo", "nome_cargo", "nome"):
                if _normalizar(req.get(chave)) == alvo:
                    return req
    return None


def _coletar_refs_por_palavra_chave(req_funcao: dict | None, palavras: tuple[str, ...]) -> dict[str, int | None]:
    coletado: dict[str, int | None] = {}
    if not req_funcao:
        return coletado
    for col, val in req_funcao.items():
        col_norm = _normalizar(col)
        if col_norm in ("id", "funcao_id", "cargo_id", "created_at", "updated_at"):
            continue
        if any(p in col_norm for p in palavras):
            for ref, qtd in _extrair_mapa_referencias(val).items():
                if ref not in coletado or coletado[ref] is None:
                    coletado[ref] = qtd
    return coletado


def _resolver_itens_catalogo(
    refs_qtd: dict[str, int | None],
    catalogo: list[dict],
    campos_rotulo: tuple[str, ...],
    manter_nao_encontrados: bool = False,
) -> list[dict]:
    if not refs_qtd:
        return []

    mapa_id = {str(item.get("id") or "").strip(): item for item in catalogo if item.get("id") is not None}
    mapa_rotulo = {}
    for item in catalogo:
        for campo in campos_rotulo:
            val_norm = _normalizar(item.get(campo))
            if val_norm:
                mapa_rotulo[val_norm] = item

    resolvidos: list[dict] = []
    vistos: set[str] = set()

    for ref, qtd in refs_qtd.items():
        item_cat = mapa_id.get(ref) or mapa_rotulo.get(_normalizar(ref))
        if item_cat:
            item_id = str(item_cat.get("id") or _normalizar(ref)).strip()
            if item_id in vistos:
                continue
            vistos.add(item_id)
            combinado = dict(item_cat)
            if qtd is not None:
                combinado["_qtd_requisito"] = qtd
            resolvidos.append(combinado)
        elif manter_nao_encontrados:
            chave = _normalizar(ref)
            if chave and chave not in vistos:
                vistos.add(chave)
                resolvidos.append({"nome": ref.upper(), "descricao": ref.upper(), "_qtd_requisito": qtd})

    return resolvidos


def _nome_exame(reg: dict) -> str:
    for c in ("nome", "nome_exame", "tipo_exame", "titulo", "descricao"):
        v = str(reg.get(c) or "").strip()
        if v:
            return v.upper()
    return "—"


def _nome_treinamento(reg: dict) -> str:
    for c in ("nome_treinamento", "nome", "titulo", "curso", "tipo_treinamento", "descricao"):
        v = str(reg.get(c) or "").strip()
        if v:
            return v.upper()
    return "—"


def _durabilidade_dias_item(item: dict) -> int:
    for campo in ("durabilidade_dias", "durabilidade", "validade_dias", "dias_durabilidade"):
        val = item.get(campo)
        if val is not None and str(val).strip() != "":
            try:
                dias = int(float(val))
                if dias > 0:
                    return dias
            except Exception:
                continue
    return 180


def _formatar_periodo_meses(val) -> str:
    if val is None or str(val).strip() == "" or str(val).strip() == "—":
        return "—"
    txt = str(val).strip().upper()
    if any(u in txt for u in ("MES", "MÊS", "DIA", "ANO")):
        return txt
    try:
        num = int(float(txt))
        return f"{num} {'MÊS' if num == 1 else 'MESES'}"
    except Exception:
        return txt


def _classificacao_banco(item_dict: dict, troca_dict: dict | None = None, eh_uniforme_item: bool = False) -> str:
    if eh_uniforme_item:
        return "UNIFORME"

    for fonte in (troca_dict or {}, item_dict or {}):
        if not isinstance(fonte, dict):
            continue
        for chave in (
            "modelo_recibo",
            "tipo_aplicacao",
            "classificacao_epi",
            "aplicacao_finalidade",
            "finalidade",
            "aplicacao",
            "tipo_recibo",
            "modelo_epi",
        ):
            norm = _normalizar(fonte.get(chave) or "")
            if not norm:
                continue
            if norm in ("camara_fria", "camara fria", "câmara fria") or norm.startswith(("camara fria", "câmara fria")):
                return "CAMARA_FRIA"
            if norm in ("padrao", "padrão", "uso geral") or norm.startswith(("uso geral", "padrao", "padrão")):
                return "PADRAO"
            if norm in ("uniforme", "uniformes") or norm.startswith("uniforme"):
                return "UNIFORME"

    return "UNIFORME"


def _obter_status_impressao(troca: dict) -> str:
    troca_id = str(troca.get("id") or "").strip()
    mapa_sessao = st.session_state.setdefault("status_impressao_recibos", {})
    if troca_id and troca_id in mapa_sessao:
        return "IMPRESSO" if _normalizar(mapa_sessao[troca_id]) == "impresso" else "PENDENTE"
    val_db = _normalizar(troca.get("status_impressao") or "")
    if val_db in ("impresso", "sim", "true", "1"):
        return "IMPRESSO"
    return "PENDENTE"


def _marcar_status_impressao(supabase, troca: dict, novo_status: str) -> None:
    status_limpo = "IMPRESSO" if _normalizar(novo_status) == "impresso" else "PENDENTE"
    troca_id = str(troca.get("id") or "").strip()
    if troca_id:
        st.session_state.setdefault("status_impressao_recibos", {})[troca_id] = status_limpo
        try:
            supabase.table("historico_trocas_epi").update({"status_impressao": status_limpo}).eq("id", troca.get("id")).execute()
        except Exception:
            pass


def _resumo_status_conjunto(itens_grupo: list[dict]) -> tuple[str, str, str]:
    if not itens_grupo:
        return "🔴", "PENDENTE", "PENDENTE"
    qtd_impressos = sum(
        1 for it in itens_grupo
        if _obter_status_impressao(it.get("_troca_raw") or {}) == "IMPRESSO"
    )
    if qtd_impressos == 0:
        return "🔴", "PENDENTE", "PENDENTE"
    if qtd_impressos < len(itens_grupo):
        return "🟠", "PARCIAL", "PARCIAL"
    return "🟢", "IMPRESSO", "IMPRESSO"


def _chave_conjunto_recibo(troca: dict, colab_id: str, dt_entrega: date | None) -> str:
    lote_id = str(
        troca.get("conjunto_id")
        or troca.get("lote_entrega_id")
        or troca.get("grupo_id")
        or ""
    ).strip()
    if lote_id:
        return f"LOTE::{colab_id}::{lote_id}"
    data_chave = dt_entrega.isoformat() if dt_entrega else "SEM_DATA"
    return f"DATA::{colab_id}::{data_chave}"


def _chave_ordem_registro(reg: dict, dt_ref: date | None) -> tuple[date, str]:
    id_str = str(reg.get("id") or "").strip()
    return (dt_ref or date.min, id_str)


def _montar_historico_colaborador(
    colab_id: str,
    nome_colab: str,
    historico_trocas: list[dict],
    exames_colab: list[dict],
    treinamentos: list[dict],
    mapa_epis: dict[str, dict],
    mapa_uniformes: dict[str, dict],
    mapa_tipos_ex: dict[str, dict],
    setor_colab: str = "—",
) -> list[dict]:
    itens: list[dict] = []

    for t in historico_trocas:
        if str(t.get("colaborador_id") or "").strip() != colab_id:
            continue
        tipo_mov = _normalizar(t.get("tipo_item") or t.get("categoria") or "")
        uid = str(t.get("uniforme_id") or "").strip()
        eid = str(t.get("epi_id") or "").strip()
        qtd_val = int(float(t.get("quantidade") or 1))
        obs_t = str(t.get("motivo") or t.get("observacoes") or "").strip().upper()
        dt_entrega_raw = t.get("data_entrega") or t.get("data_troca") or t.get("created_at")
        dt_entrega = _parse_data(dt_entrega_raw)
        status_imp = _obter_status_impressao(t)
        conjunto_key = _chave_conjunto_recibo(t, colab_id, dt_entrega)

        eh_uniforme_cadastro = (tipo_mov in ("uniforme", "uniformes")) or bool(uid)
        if eh_uniforme_cadastro:
            u_obj = mapa_uniformes.get(uid, {})
            nome_u = str(u_obj.get("descricao") or u_obj.get("nome") or "UNIFORME").strip().upper()
            tam_u = str(u_obj.get("tamanho") or "").strip().upper()
            sku_u = str(u_obj.get("codigo_sku") or u_obj.get("sku") or "—").strip().upper()
            rotulo_item = f"{nome_u} ({tam_u})" if tam_u else nome_u
            dur_dias = _durabilidade_dias_item(u_obj)

            dt_venc_calc = (dt_entrega + timedelta(days=dur_dias)) if dt_entrega else _parse_data(t.get("data_vencimento"))
            bol_u, rot_u = _indicador_vencimento(dt_venc_calc)
            det_u = f"QTD: {qtd_val} | DUR.: {dur_dias} DIAS" + (f" — {obs_t}" if obs_t else "")
            itens.append({
                "Colaborador": nome_colab,
                "Categoria": "UNIFORMES",
                "Tipo": "TROCA DE UNIFORME",
                "Item": rotulo_item,
                "Data": _formatar_data_br(dt_entrega),
                "_dt_ordem": dt_entrega or date.min,
                "_dt_entrega": dt_entrega,
                "Vencimento": _formatar_data_br(dt_venc_calc),
                "Status": f"{bol_u} {rot_u}",
                "Recibo": f"{'🟢 IMPRESSO' if status_imp == 'IMPRESSO' else '🔴 PENDENTE'}",
                "_status_impressao": status_imp,
                "_permite_recibo": True,
                "_conjunto_key": conjunto_key,
                "_troca_raw": t,
                "_item_dict": u_obj,
                "_qtd": qtd_val,
                "_ca": "—",
                "_sku": sku_u,
                "_modelo_classificado": "UNIFORME",
                "Detalhes": det_u,
            })
        else:
            ep = mapa_epis.get(eid, {})
            nome_e = str(ep.get("descricao") or ep.get("nome_epi") or ep.get("nome") or "EPI").strip().upper()
            ca_e = str(ep.get("numero_ca") or ep.get("ca") or ep.get("codigo_ca") or "—").strip().upper()
            sku_e = str(ep.get("codigo_sku") or ep.get("sku") or "—").strip().upper()
            dur_dias = _durabilidade_dias_item(ep)

            dt_venc_calc = (dt_entrega + timedelta(days=dur_dias)) if dt_entrega else _parse_data(t.get("data_vencimento"))
            bol_epi, rot_epi = _indicador_vencimento(dt_venc_calc)
            det_t = f"QTD: {qtd_val} | DUR.: {dur_dias} DIAS" + (f" — {obs_t}" if obs_t else "")
            mod_class = _classificacao_banco(ep, t, eh_uniforme_item=False)
            cat_exib = "UNIFORMES" if mod_class == "UNIFORME" else "EPIS"
            tipo_exib = "TROCA DE UNIFORME" if mod_class == "UNIFORME" else "TROCA DE EPI"
            itens.append({
                "Colaborador": nome_colab,
                "Categoria": cat_exib,
                "Tipo": tipo_exib,
                "Item": nome_e,
                "Data": _formatar_data_br(dt_entrega),
                "_dt_ordem": dt_entrega or date.min,
                "_dt_entrega": dt_entrega,
                "Vencimento": _formatar_data_br(dt_venc_calc),
                "Status": f"{bol_epi} {rot_epi}",
                "Recibo": f"{'🟢 IMPRESSO' if status_imp == 'IMPRESSO' else '🔴 PENDENTE'}",
                "_status_impressao": status_imp,
                "_permite_recibo": True,
                "_conjunto_key": conjunto_key,
                "_troca_raw": t,
                "_item_dict": ep,
                "_qtd": qtd_val,
                "_ca": ca_e,
                "_sku": sku_e,
                "_modelo_classificado": mod_class,
                "Detalhes": det_t,
            })

    for ex in exames_colab:
        if str(ex.get("colaborador_id") or "").strip() != colab_id:
            continue
        tx_id = str(ex.get("tipo_exame_id") or ex.get("exame_id") or "").strip()
        tx_info = mapa_tipos_ex.get(tx_id, {})
        nome_ex = _nome_exame({**tx_info, **ex})
        dt_real = _parse_data(ex.get("data_realizacao") or ex.get("data_exame") or ex.get("created_at"))
        venc_raw = ex.get("data_vencimento") or ex.get("proximo_vencimento") or ex.get("validade")
        bol, rot = _indicador_vencimento(venc_raw)
        det_ex = str(ex.get("observacoes") or ex.get("resultado") or "").strip().upper()
        if not det_ex:
            det_ex = f"EXAME REALIZADO / RENOVADO (VENC.: {_formatar_data_br(venc_raw)})"
        itens.append({
            "Colaborador": nome_colab,
            "Categoria": "EXAMES",
            "Tipo": "RENOVAÇÃO DE EXAME",
            "Item": nome_ex,
            "Data": _formatar_data_br(dt_real),
            "_dt_ordem": dt_real or _parse_data(venc_raw) or date.min,
            "Vencimento": _formatar_data_br(venc_raw),
            "Status": f"{bol} {rot}",
            "Recibo": "— (NÃO SE APLICA)",
            "_status_impressao": "N/A",
            "_permite_recibo": False,
            "Detalhes": det_ex,
        })

    for tr in treinamentos:
        tr_cid = str(tr.get("colaborador_id") or "").strip()
        if not tr_cid or tr_cid != colab_id:
            continue
        nome_tr = _nome_treinamento(tr)
        venc_raw = tr.get("data_vencimento") or tr.get("validade")
        dt_mov_tr = _parse_data(tr.get("data_realizacao") or tr.get("data_conclusao"))
        if not dt_mov_tr and not venc_raw:
            continue
        bol, rot = _indicador_vencimento(venc_raw)
        det_tr = str(tr.get("observacoes") or tr.get("carga_horaria") or "").strip().upper()
        if not det_tr:
            det_tr = f"TREINAMENTO REALIZADO / RENOVADO (VENC.: {_formatar_data_br(venc_raw)})"
        itens.append({
            "Colaborador": nome_colab,
            "Categoria": "TREINAMENTOS",
            "Tipo": "RENOVAÇÃO DE TREINAMENTO",
            "Item": nome_tr,
            "Data": _formatar_data_br(dt_mov_tr or venc_raw),
            "_dt_ordem": dt_mov_tr or _parse_data(venc_raw) or date.min,
            "Vencimento": _formatar_data_br(venc_raw),
            "Status": f"{bol} {rot}",
            "Recibo": "— (NÃO SE APLICA)",
            "_status_impressao": "N/A",
            "_permite_recibo": False,
            "Detalhes": det_tr,
        })

    itens.sort(key=lambda x: x.get("_dt_ordem") or date.min, reverse=True)
    return itens


def _agrupar_conjuntos_recibos(entregas_recibo: list[dict]) -> list[dict]:
    grupos_dict: dict[str, dict] = {}
    for ent in entregas_recibo:
        chave = str(ent.get("_conjunto_key") or f"ITEM::{id(ent)}").strip()
        dt_ent = ent.get("_dt_entrega") or _parse_data(ent.get("Data"))
        if chave not in grupos_dict:
            if chave.startswith("LOTE::"):
                partes = chave.split("::", 2)
                rotulo_id = partes[2] if len(partes) > 2 else chave
                titulo_grupo = f"Conjunto #{rotulo_id} — {_formatar_data_br(dt_ent)}"
            else:
                titulo_grupo = f"Conjunto do Dia — {_formatar_data_br(dt_ent)}"

            grupos_dict[chave] = {
                "chave": chave,
                "titulo": titulo_grupo,
                "data_ref": dt_ent,
                "itens": [],
            }
        grupos_dict[chave]["itens"].append(ent)

    grupos = list(grupos_dict.values())
    grupos.sort(key=lambda g: g.get("data_ref") or date.min, reverse=True)
    return grupos


def _texto_pdf_seguro(texto: str) -> str:
    s = str(texto or "")
    s = s.replace("—", "-").replace("–", "-").replace("•", "-")
    nfkd = unicodedata.normalize("NFKD", s)
    sem_acentos = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    return sem_acentos.encode("ascii", "ignore").decode("ascii")


def _escapar_pdf(texto: str) -> str:
    limpo = _texto_pdf_seguro(texto)
    return limpo.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _largura_texto_pdf(texto: str, font_size: float) -> float:
    """Calcula a largura real aproximada em pontos usando a métrica da fonte Helvetica."""
    limpo = _texto_pdf_seguro(texto)
    total_units = 0
    for ch in limpo:
        code = ord(ch)
        total_units += _HELVETICA_WIDTHS.get(code, 556)
    return (total_units / 1000.0) * font_size


def _quebrar_linhas_por_largura(texto: str, usable_w: float, font_size: float) -> list[str]:
    """Quebra o texto palavra por palavra respeitando estritamente a largura útil em pontos."""
    palavras = _texto_pdf_seguro(texto).split()
    if not palavras:
        return [""]
    espaco_w = _largura_texto_pdf(" ", font_size)
    linhas: list[str] = []
    atual_palavras: list[str] = []
    atual_w = 0.0

    for p in palavras:
        pw = _largura_texto_pdf(p, font_size)
        if pw > usable_w:
            if atual_palavras:
                linhas.append(" ".join(atual_palavras))
                atual_palavras = []
                atual_w = 0.0
            pedaco = ""
            for ch in p:
                ch_w = _largura_texto_pdf(ch, font_size)
                if _largura_texto_pdf(pedaco + ch, font_size) <= usable_w:
                    pedaco += ch
                else:
                    if pedaco:
                        linhas.append(pedaco)
                    pedaco = ch if ch_w <= usable_w else ch
            if pedaco:
                atual_palavras = [pedaco]
                atual_w = _largura_texto_pdf(pedaco, font_size)
            continue

        if not atual_palavras:
            atual_palavras = [p]
            atual_w = pw
        else:
            cand_w = atual_w + espaco_w + pw
            if cand_w <= usable_w:
                atual_palavras.append(p)
                atual_w = cand_w
            else:
                linhas.append(" ".join(atual_palavras))
                atual_palavras = [p]
                atual_w = pw

    if atual_palavras:
        linhas.append(" ".join(atual_palavras))

    return linhas or [""]


def _quebrar_linhas(texto: str, max_chars: int) -> list[str]:
    palavras = _texto_pdf_seguro(texto).split()
    if not palavras:
        return [""]
    linhas: list[str] = []
    atual = ""
    for p in palavras:
        if len(p) > max_chars:
            if atual:
                linhas.append(atual)
                atual = ""
            for i in range(0, len(p), max_chars):
                pedaco = p[i : i + max_chars]
                if len(pedaco) == max_chars:
                    linhas.append(pedaco)
                else:
                    atual = pedaco
        elif not atual:
            atual = p
        elif len(atual) + 1 + len(p) <= max_chars:
            atual += " " + p
        else:
            linhas.append(atual)
            atual = p
    if atual:
        linhas.append(atual)
    return linhas or [""]


def _carregar_logo_rgb_para_pdf() -> tuple[int, int, bytes] | None:
    if Image is None:
        return None
    for caminho in CAMINHOS_LOGO_CANDIDATOS:
        if os.path.isfile(caminho):
            try:
                img = Image.open(caminho)
                if img.mode in ("RGBA", "LA") or "transparency" in img.info:
                    rgba = img.convert("RGBA")
                    bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
                    img_rgb = Image.alpha_composite(bg, rgba).convert("RGB")
                else:
                    img_rgb = img.convert("RGB")
                w, h = img_rgb.size
                if w > 0 and h > 0:
                    return w, h, img_rgb.tobytes("raw", "RGB")
            except Exception:
                continue
    return None


def _montar_pdf_com_comandos(paginas_cmds: list[list[str]], page_w: float, page_h: float, logo_img) -> bytes:
    has_logo_img = logo_img is not None
    objetos: list[bytes] = []
    num_pag = len(paginas_cmds)

    if has_logo_img:
        iw, ih, rgb_bytes = logo_img
        img_stream = zlib.compress(rgb_bytes, level=6)
        img_obj_id = 5
        page_start_id = 6
        xobj_ref = f"/XObject << /ImLogo {img_obj_id} 0 R >> "
    else:
        img_obj_id = None
        page_start_id = 5
        xobj_ref = ""

    page_ids = [page_start_id + i * 2 for i in range(num_pag)]
    content_ids = [page_start_id + i * 2 + 1 for i in range(num_pag)]

    objetos.append(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objetos.append(f"2 0 obj\n<< /Type /Pages /Kids [{kids}] /Count {num_pag} >>\nendobj\n".encode("ascii"))
    objetos.append(b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n")
    objetos.append(b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>\nendobj\n")

    if has_logo_img and img_obj_id is not None:
        iw, ih, _ = logo_img
        img_obj = (
            f"{img_obj_id} 0 obj\n"
            f"<< /Type /XObject /Subtype /Image /Width {iw} /Height {ih} "
            f"/ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /FlateDecode "
            f"/Length {len(img_stream)} >>\n"
            f"stream\n"
        ).encode("ascii") + img_stream + b"\nendstream\nendobj\n"
        objetos.append(img_obj)

    for i_p, cmds_p in enumerate(paginas_cmds):
        pid = page_ids[i_p]
        cid = content_ids[i_p]
        stream_bytes = ("\n".join(cmds_p)).encode("ascii", "ignore")
        page_obj = (
            f"{pid} 0 obj\n"
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {int(page_w)} {int(page_h)}] "
            f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> {xobj_ref}>> "
            f"/Contents {cid} 0 R >>\n"
            f"endobj\n"
        ).encode("ascii")
        content_obj = (
            f"{cid} 0 obj\n"
            f"<< /Length {len(stream_bytes)} >>\n"
            f"stream\n"
        ).encode("ascii") + stream_bytes + b"\nendstream\nendobj\n"
        objetos.append(page_obj)
        objetos.append(content_obj)

    buf = io.BytesIO()
    buf.write(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objetos:
        offsets.append(buf.tell())
        buf.write(obj)

    xref_pos = buf.tell()
    total_objs = len(objetos) + 1
    buf.write(f"xref\n0 {total_objs}\n".encode("ascii"))
    buf.write(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.write(f"{off:010d} 00000 n \n".encode("ascii"))

    buf.write(
        f"trailer\n<< /Size {total_objs} /Root 1 0 R >>\n"
        f"startxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return buf.getvalue()


def _desenhar_cabecalho_logo(
    cmds: list[str],
    margin_x: float,
    top_header_y: float,
    logo_img,
    logo_draw_w: float,
    logo_draw_h: float,
    titulo_doc: str,
    subtitulo_doc: str = "",
) -> float:
    has_logo_img = logo_img is not None
    if has_logo_img:
        y_img = top_header_y - logo_draw_h + 4.0
        cmds.append(f"q {logo_draw_w:.2f} 0 0 {logo_draw_h:.2f} {margin_x:.2f} {y_img:.2f} cm /ImLogo Do Q")
    else:
        cmds.append("0.04 0.22 0.33 rg")
        cmds.append(f"BT /F2 12 Tf {margin_x:.1f} {top_header_y - 11:.1f} Td ({_escapar_pdf('GLOBEX')}) Tj ET")
        cmds.append(f"BT /F1 7.5 Tf {margin_x + 8:.1f} {top_header_y - 21:.1f} Td ({_escapar_pdf('MULTIMODAL')}) Tj ET")

    x_info = margin_x + (logo_draw_w + 12.0 if has_logo_img else 88.0)
    cmds.append("0.04 0.22 0.33 rg")
    for idx_t, l_t in enumerate(_quebrar_linhas(titulo_doc, 68)):
        cmds.append(f"BT /F2 10.5 Tf {x_info:.1f} {top_header_y - 9.0 - idx_t * 12.0:.1f} Td ({_escapar_pdf(l_t)}) Tj ET")

    y_sub = top_header_y - 22.0
    if subtitulo_doc:
        cmds.append("0.72 0.11 0.11 rg")
        cmds.append(f"BT /F2 9 Tf {x_info:.1f} {y_sub:.1f} Td ({_escapar_pdf(subtitulo_doc)}) Tj ET")
        y_sub -= 12.0

    cmds.append("0.18 0.22 0.28 rg")
    cmds.append(
        f"BT /F1 8.5 Tf {x_info:.1f} {y_sub:.1f} Td "
        f"({_escapar_pdf('Empresa: Globex Armazenagem Multimodal Ltda')}) Tj ET"
    )

    y_line = y_sub - 10.0
    cmds.append("0.04 0.22 0.33 RG 1.2 w")
    cmds.append(f"{margin_x:.1f} {y_line:.1f} m {595.0 - margin_x:.1f} {y_line:.1f} l S")
    return y_line - 14.0


def _desenhar_paragrafo_alinhado(
    cmds: list[str],
    texto: str,
    margin_x: float,
    y_start: float,
    usable_w: float,
    font_name: str = "/F1",
    font_size: float = 7.5,
    line_height: float = 9.5,
) -> float:
    """Alinha as laterais com precisão usando a largura real da fonte sem estourar margens."""
    linhas = _quebrar_linhas_por_largura(texto, usable_w, font_size)
    y_curr = y_start
    num_linhas = len(linhas)

    for i, linha in enumerate(linhas):
        linha_limpa = linha.strip()
        palavras = linha_limpa.split()
        eh_ultima_linha = (i == num_linhas - 1)
        largura_atual = _largura_texto_pdf(linha_limpa, font_size)

        # Distribui o espaço restante apenas quando a linha já preencheu >= 80% da largura
        # e não exige espaçamento exagerado entre palavras
        if len(palavras) > 1 and not eh_ultima_linha and largura_atual >= 0.80 * usable_w:
            sobra = max(0.0, usable_w - largura_atual)
            word_spacing = sobra / (len(palavras) - 1)
            if word_spacing <= 2.2:
                cmds.append(
                    f"BT {font_name} {font_size} Tf {word_spacing:.2f} Tw "
                    f"{margin_x:.1f} {y_curr:.1f} Td ({_escapar_pdf(linha_limpa)}) Tj 0 Tw ET"
                )
            else:
                cmds.append(
                    f"BT {font_name} {font_size} Tf {margin_x:.1f} {y_curr:.1f} Td "
                    f"({_escapar_pdf(linha_limpa)}) Tj ET"
                )
        else:
            cmds.append(
                f"BT {font_name} {font_size} Tf {margin_x:.1f} {y_curr:.1f} Td "
                f"({_escapar_pdf(linha_limpa)}) Tj ET"
            )

        y_curr -= line_height

    return y_curr


def _gerar_pdf_recibo_entrega_bytes(
    categoria: str,
    modelo_epi: str,
    resumo_colab: dict,
    item_nome: str,
    quantidade: int,
    data_entrega: date | None,
    ca_epi: str = "—",
    sku_item: str = "—",
    motivo_obs: str = "",
    lista_itens_multiplos: list[dict] | None = None,
) -> bytes:
    page_w = 595.0
    page_h = 842.0
    margin_x = 34.0
    usable_w = page_w - 2 * margin_x

    logo_img = _carregar_logo_rgb_para_pdf()
    logo_draw_w = 82.0
    logo_draw_h = 32.0
    if logo_img is not None:
        iw, ih, _ = logo_img
        prop = min(logo_draw_w / float(iw), logo_draw_h / float(ih))
        logo_draw_w = iw * prop
        logo_draw_h = ih * prop

    mod_norm = _normalizar(modelo_epi)
    eh_uniforme = (_normalizar(categoria) in ("uniforme", "uniformes")) or (mod_norm == "uniforme")
    eh_camara_fria = (not eh_uniforme) and (mod_norm == "camara_fria")

    if eh_uniforme:
        titulo_doc = "RECIBO DE ENTREGA DE UNIFORME"
        subtitulo_doc = ""
    elif eh_camara_fria:
        titulo_doc = "FICHA DE FORNECIMENTO DE EQUIPAMENTO DE PROTECAO INDIVIDUAL - EPI"
        subtitulo_doc = "AGENTE FISICO: FRIO"
    else:
        titulo_doc = "FICHA DE FORNECIMENTO DE EQUIPAMENTO DE PROTECAO INDIVIDUAL (EPI)"
        subtitulo_doc = ""

    cmds: list[str] = []
    y = _desenhar_cabecalho_logo(
        cmds, margin_x, page_h - 30.0, logo_img, logo_draw_w, logo_draw_h, titulo_doc, subtitulo_doc
    )

    nome_trab = resumo_colab.get("colaborador", "-")
    funcao_trab = resumo_colab.get("funcao", "-")
    admissao_trab = resumo_colab.get("admissao", "_____ /_____ /________")

    cmds.append("0.11 0.15 0.21 rg")
    cmds.append(f"BT /F2 8.5 Tf {margin_x:.1f} {y:.1f} Td ({_escapar_pdf(f'Nome do Trabalhador: {nome_trab}')}) Tj ET")
    y -= 13.0
    cmds.append(
        f"BT /F2 8.5 Tf {margin_x:.1f} {y:.1f} Td "
        f"({_escapar_pdf(f'Funcao: {funcao_trab}          Admissao: {admissao_trab}')}) Tj ET"
    )
    y -= 16.0

    if not eh_uniforme:
        cmds.append(f"BT /F2 8.5 Tf {margin_x:.1f} {y:.1f} Td ({_escapar_pdf('TERMO DE RESPONSABILIDADE')}) Tj ET")
        y -= 11.0

        termo_padrao = (
            "Declaro sob minha inteira responsabilidade a guarda e conservacao dos equipamentos de "
            "protecao individual constantes nesta ficha de EPI. Assumo tambem a responsabilidade de "
            "devolve-los integralmente ou parcialmente, quando solicitado, ou por ocasiao de eventual "
            "rescisao de contrato, na data do respectivo aviso de qualquer das partes. "
            "Tambem estou ciente que, na eventualidade de danificar ou extraviar o equipamento por ato "
            "doloso ou culposo, estarei sujeito ao desconto do valor em meu salario, conforme paragrafo "
            "unico do art. 158 da CLT. Tambem me comprometo a utiliza-los de forma correta e de acordo "
            "com as instrucoes de treinamento referentes ao uso correto, guarda, conservacao e "
            "higienizacao dos EPI, recebidas na presente data, fornecidas pela Empresa. Tambem estou "
            "ciente que a nao utilizacao dos mesmos em minhas atividades profissionais, e ato faltoso e "
            "passivel de punicoes legais e disciplinares de acordo com a Consolidacao das Leis do "
            "Trabalho (CLT) - Capitulo V - Secao I - Art. 158o. c/c Norma Regulamentadora (NR) - "
            "NR-1 e NR-6, disciplinadas pela Portaria MTb. n. 3.214/78 e artigo 191, itens I e II da "
            "CLT e sumula n. 80 do TST."
        )
        cmds.append("0.15 0.19 0.25 rg")
        y = _desenhar_paragrafo_alinhado(cmds, termo_padrao, margin_x, y, usable_w, font_name="/F1", font_size=7.5, line_height=9.5)
        y -= 5.0

        cmds.append("0.11 0.15 0.21 rg")
        if eh_camara_fria:
            cmds.append(f"BT /F2 8 Tf {margin_x:.1f} {y:.1f} Td ({_escapar_pdf('Cabe ao trabalhador, quanto ao EPI:')}) Tj ET")
            y -= 10.0
        else:
            cmds.append(f"BT /F2 8 Tf {margin_x:.1f} {y:.1f} Td ({_escapar_pdf('6.6 Responsabilidades do trabalhador')}) Tj ET")
            y -= 10.0
            cmds.append(f"BT /F2 8 Tf {margin_x:.1f} {y:.1f} Td ({_escapar_pdf('6.6.1 Cabe ao trabalhador, quanto ao EPI:')}) Tj ET")
            y -= 10.0

        alineas = [
            "a) usar o fornecido pela organizacao, observado o disposto no item 6.5.2;",
            "b) utilizar apenas para a finalidade a que se destina;",
            "c) responsabilizar-se pela limpeza, guarda e conservacao;",
            "d) comunicar a organizacao quando extraviado, danificado ou qualquer alteracao que o torne improprio para uso; e",
            "e) cumprir as determinacoes da organizacao sobre o uso adequado.",
        ]
        cmds.append("0.15 0.19 0.25 rg")
        for al in alineas:
            y = _desenhar_paragrafo_alinhado(cmds, al, margin_x + 4.0, y, usable_w - 4.0, font_name="/F1", font_size=7.5, line_height=9.2)

        if eh_camara_fria:
            y -= 3.0
            texto_frio = (
                "Os EPIs relacionados nesta ficha sao de uso exclusivo dos colaboradores da organizacao "
                "e seu uso e obrigatorio durante a permanencia e o desempenho de atividades no interior "
                "das camaras frias, conforme os riscos e orientacoes de seguranca aplicaveis. E vedada "
                "a retirada dos EPIs das dependencias da empresa, salvo quando expressamente autorizada. "
                "Declaro estar ciente de que constitui ato faltoso do empregado a recusa injustificada "
                "do uso dos EPIs, conforme Art. 158, Lei 6.514 de 22.12.77, Capitulo V da CLT. A empresa "
                "realizara a substituicao dos EPIs sempre que necessario, bem como sua higienizacao e "
                "manutencao periodica, quando aplicaveis, conforme as orientacoes do fabricante e os "
                "procedimentos internos."
            )
            y = _desenhar_paragrafo_alinhado(cmds, texto_frio, margin_x, y, usable_w, font_name="/F1", font_size=7.5, line_height=9.2)
    else:
        termo_uni = (
            "Declaro sob minha inteira responsabilidade a guarda e conservacao dos uniformes "
            "constantes neste recibo. Assumo tambem a responsabilidade de devolve-los integralmente "
            "ou parcialmente, quando solicitado, ou por ocasiao de eventual rescisao de contrato, na "
            "data do respectivo aviso de qualquer das partes. Tambem estou ciente que, na eventualidade "
            "de danificar ou extraviar o uniforme por ato doloso ou culposo, estarei sujeito ao "
            "desconto do valor em meu salario, conforme paragrafo unico do art. 158 da CLT. Tambem "
            "me comprometo a utiliza-los de forma correta e de acordo com as instrucoes referentes "
            "ao uso correto, guarda, conservacao e higienizacao, recebidas na presente data, "
            "fornecidas pela Empresa, bem como cumprir as normas internas da organizacao."
        )
        cmds.append("0.15 0.19 0.25 rg")
        y = _desenhar_paragrafo_alinhado(cmds, termo_uni, margin_x, y, usable_w, font_name="/F1", font_size=7.5, line_height=9.5)

    y -= 10.0
    dt_ref = data_entrega or date.today()
    mes_nome = MESES_PT.get(dt_ref.month, "")
    cmds.append("0.11 0.15 0.21 rg")
    cmds.append(
        f"BT /F1 8.5 Tf {margin_x:.1f} {y:.1f} Td "
        f"({_escapar_pdf(f'Indaiatuba, {dt_ref.day:02d} de {mes_nome} de {dt_ref.year}')}) Tj ET"
    )
    y -= 16.0

    col_w = [82.0, 56.0, 219.0, 65.0, usable_w - 422.0]
    headers = (
        ["Data Entrega", "QTDE", "Uniforme / SKU", "Ref.", "Assinatura"]
        if eh_uniforme
        else ["Data Entrega", "QTDE", "Tipo de E.P.I.", "CA do EPI", "Assinatura"]
    )

    h_hdr = 20.0
    bot_hdr = y - h_hdr
    cmds.append("0.04 0.22 0.33 rg")
    cmds.append(f"{margin_x:.1f} {bot_hdr:.1f} {usable_w:.1f} {h_hdr:.1f} re f")
    cmds.append("0.04 0.22 0.33 RG 0.6 w")
    cmds.append(f"{margin_x:.1f} {bot_hdr:.1f} {usable_w:.1f} {h_hdr:.1f} re S")

    x_cur = margin_x
    cmds.append("1.00 1.00 1.00 rg")
    for i_c, h_txt in enumerate(headers):
        if i_c > 0:
            cmds.append("0.20 0.36 0.46 RG 0.5 w")
            cmds.append(f"{x_cur:.1f} {bot_hdr:.1f} m {x_cur:.1f} {y:.1f} l S")
        cmds.append(f"BT /F2 7.5 Tf {x_cur + 4:.1f} {bot_hdr + 6.5:.1f} Td ({_escapar_pdf(h_txt)}) Tj ET")
        x_cur += col_w[i_c]

    y = bot_hdr

    linhas_tabela = []
    if lista_itens_multiplos:
        for item_m in lista_itens_multiplos:
            dt_m = _parse_data(item_m.get("Data")) or dt_ref
            qtd_m = str(int(item_m.get("_qtd") or 1))
            nome_m = str(item_m.get("Item") or "ITEM").strip()
            ca_m = str(item_m.get("_ca") or "—").strip()
            sku_m = str(item_m.get("_sku") or "—").strip()

            if eh_uniforme:
                desc_col = f"{nome_m}" + (f" (SKU: {sku_m})" if sku_m and sku_m != "—" else "")
                ref_col = "UNIFORME"
            else:
                desc_col = nome_m
                ref_col = ca_m or "—"

            linhas_tabela.append([_formatar_data_br(dt_m), qtd_m, desc_col, ref_col, ""])
    else:
        if eh_uniforme:
            desc_col = f"{item_nome}" + (f" (SKU: {sku_item})" if sku_item and sku_item != "—" else "")
            ref_col = "UNIFORME"
        else:
            desc_col = item_nome
            ref_col = ca_epi or "—"
        linhas_tabela.append([_formatar_data_br(dt_ref), str(int(quantidade)), desc_col, ref_col, ""])

    for valores in linhas_tabela:
        h_row = 26.0
        bot_row = y - h_row
        cmds.append("1.00 1.00 1.00 rg")
        cmds.append(f"{margin_x:.1f} {bot_row:.1f} {usable_w:.1f} {h_row:.1f} re f")
        cmds.append("0.78 0.82 0.87 RG 0.6 w")
        cmds.append(f"{margin_x:.1f} {bot_row:.1f} {usable_w:.1f} {h_row:.1f} re S")

        x_cur = margin_x
        cmds.append("0.11 0.15 0.21 rg")
        for i_c, val_txt in enumerate(valores):
            if i_c > 0:
                cmds.append(f"{x_cur:.1f} {bot_row:.1f} m {x_cur:.1f} {y:.1f} l S")
            lin_v = _quebrar_linhas(val_txt, 34 if i_c == 2 else 14)[0]
            cmds.append(f"BT /F1 7.5 Tf {x_cur + 4:.1f} {bot_row + 9.5:.1f} Td ({_escapar_pdf(lin_v)}) Tj ET")
            x_cur += col_w[i_c]
        y = bot_row

    y -= 14.0
    if motivo_obs:
        cmds.append("0.32 0.36 0.42 rg")
        for l_obs in _quebrar_linhas(f"Observacoes / Motivo: {motivo_obs}", 96):
            cmds.append(f"BT /F1 7.5 Tf {margin_x:.1f} {y:.1f} Td ({_escapar_pdf(l_obs)}) Tj ET")
            y -= 9.5

    return _montar_pdf_com_comandos([cmds], page_w, page_h, logo_img)


def _gerar_pdf_auditoria_bytes(resumo_colab: dict, linhas_historico: list[dict]) -> bytes:
    try:
        agora = datetime.now(ZoneInfo("America/Sao_Paulo"))
    except Exception:
        agora = datetime.now()
    emitido_em = agora.strftime("%d/%m/%Y as %H:%M")

    page_w = 595.0
    page_h = 842.0
    margin_x = 34.0
    usable_w = page_w - 2 * margin_x

    logo_img = _carregar_logo_rgb_para_pdf()
    has_logo_img = logo_img is not None
    logo_draw_w = 88.0
    logo_draw_h = 34.0
    if has_logo_img:
        iw, ih, _ = logo_img
        proporcao = min(logo_draw_w / float(iw), logo_draw_h / float(ih))
        logo_draw_w = iw * proporcao
        logo_draw_h = ih * proporcao

    paginas_cmds: list[list[str]] = []

    def nova_pagina() -> tuple[list[str], float]:
        cmds: list[str] = []
        top_header_y = page_h - 32.0
        if has_logo_img:
            y_img = top_header_y - logo_draw_h + 4.0
            cmds.append(f"q {logo_draw_w:.2f} 0 0 {logo_draw_h:.2f} {margin_x:.2f} {y_img:.2f} cm /ImLogo Do Q")
        else:
            cmds.append("0.04 0.22 0.33 rg")
            cmds.append(f"BT /F2 13 Tf {margin_x:.1f} {top_header_y - 11:.1f} Td ({_escapar_pdf('GLOBEX')}) Tj ET")
            cmds.append(f"BT /F1 7.5 Tf {margin_x + 12:.1f} {top_header_y - 22:.1f} Td ({_escapar_pdf('MULTIMODAL')}) Tj ET")

        x_info = margin_x + (logo_draw_w + 14.0 if has_logo_img else 96.0)
        cmds.append("0.11 0.15 0.21 rg")
        cmds.append(
            f"BT /F2 11.5 Tf {x_info:.1f} {top_header_y - 10:.1f} Td "
            f"({_escapar_pdf('GLOBEX MULTIMODAL')}) Tj ET"
        )

        cmds.append("0.18 0.22 0.28 rg")
        l_sub1 = _quebrar_linhas(
            "Comprovante de Trocas de EPI / Uniforme e Renovacoes de Exames / Treinamentos (Auditoria / Fiscalizacao)",
            72,
        )
        y_sub = top_header_y - 22.0
        for idx_s, s_txt in enumerate(l_sub1):
            cmds.append(
                f"BT /F1 9 Tf {x_info:.1f} {y_sub - idx_s * 11.0:.1f} Td ({_escapar_pdf(s_txt)}) Tj ET"
            )

        y_emit = y_sub - len(l_sub1) * 11.0 - 1.0
        cmds.append("0.38 0.42 0.48 rg")
        cmds.append(
            f"BT /F1 8.5 Tf {x_info:.1f} {y_emit:.1f} Td "
            f"({_escapar_pdf(f'Emitido em: {emitido_em}')}) Tj ET"
        )

        y_line = y_emit - 10.0
        cmds.append("0.12 0.42 0.72 RG 1.2 w")
        cmds.append(f"{margin_x:.1f} {y_line:.1f} m {page_w - margin_x:.1f} {y_line:.1f} l S")

        y_cursor = y_line - 22.0
        cmds.append("0.11 0.15 0.21 rg")
        cmds.append(
            f"BT /F2 11 Tf {margin_x:.1f} {y_cursor:.1f} Td ({_escapar_pdf('Dados do Colaborador')}) Tj ET"
        )
        y_cursor -= 10.0

        grid_rows = [
            ("Nome Completo", resumo_colab.get("colaborador", "-"), "Matricula", resumo_colab.get("matricula", "-")),
            ("Cargo / Funcao", resumo_colab.get("funcao", "-"), "Setor / C.C.", resumo_colab.get("setor", "-")),
            ("Status", resumo_colab.get("status", "-"), "Admissao", resumo_colab.get("admissao", "-")),
        ]
        col_w = usable_w / 4.0
        row_h = 22.0
        for r_idx, (l1, v1, l2, v2) in enumerate(grid_rows):
            top_y = y_cursor - r_idx * row_h
            bot_y = top_y - row_h

            cmds.append("0.94 0.96 0.98 rg")
            cmds.append(f"{margin_x:.1f} {bot_y:.1f} {col_w:.1f} {row_h:.1f} re f")
            cmds.append(f"{margin_x + 2 * col_w:.1f} {bot_y:.1f} {col_w:.1f} {row_h:.1f} re f")

            cmds.append("1.00 1.00 1.00 rg")
            cmds.append(f"{margin_x + col_w:.1f} {bot_y:.1f} {col_w:.1f} {row_h:.1f} re f")
            cmds.append(f"{margin_x + 3 * col_w:.1f} {bot_y:.1f} {col_w:.1f} {row_h:.1f} re f")

            cmds.append("0.78 0.82 0.87 RG 0.6 w")
            cmds.append(f"{margin_x:.1f} {bot_y:.1f} {usable_w:.1f} {row_h:.1f} re S")
            for c_i in (1, 2, 3):
                x_div = margin_x + c_i * col_w
                cmds.append(f"{x_div:.1f} {bot_y:.1f} m {x_div:.1f} {top_y:.1f} l S")

            cmds.append("0.22 0.26 0.32 rg")
            cmds.append(f"BT /F1 7.5 Tf {margin_x + 5:.1f} {bot_y + 8.0:.1f} Td ({_escapar_pdf(l1)}) Tj ET")
            cmds.append(f"BT /F1 7.5 Tf {margin_x + 2 * col_w + 5:.1f} {bot_y + 8.0:.1f} Td ({_escapar_pdf(l2)}) Tj ET")

            cmds.append("0.11 0.15 0.21 rg")
            cmds.append(
                f"BT /F1 7.5 Tf {margin_x + col_w + 5:.1f} {bot_y + 8.0:.1f} Td "
                f"({_escapar_pdf(_quebrar_linhas(str(v1), 28)[0])}) Tj ET"
            )
            cmds.append(
                f"BT /F1 7.5 Tf {margin_x + 3 * col_w + 5:.1f} {bot_y + 8.0:.1f} Td "
                f"({_escapar_pdf(_quebrar_linhas(str(v2), 28)[0])}) Tj ET"
            )

        y_cursor = y_cursor - len(grid_rows) * row_h - 24.0
        cmds.append("0.11 0.15 0.21 rg")
        cmds.append(
            f"BT /F2 11 Tf {margin_x:.1f} {y_cursor:.1f} Td "
            f"({_escapar_pdf('Registro de Trocas Realizadas e Renovacoes Efetuadas')}) Tj ET"
        )
        y_cursor -= 12.0
        return cmds, y_cursor

    w_data = 82.0
    w_tipo = 136.0
    w_item = 102.0
    w_det = usable_w - (w_data + w_tipo + w_item)
    col_widths = [w_data, w_tipo, w_item, w_det]
    headers = ["Data Realizacao", "Tipo de Registro", "Item", "Detalhes / Observacoes"]

    def desenhar_cabecalho_tabela(cmds: list[str], y_top: float) -> float:
        h_hdr = 22.0
        bot_y = y_top - h_hdr
        cmds.append("0.04 0.22 0.33 rg")
        cmds.append(f"{margin_x:.1f} {bot_y:.1f} {usable_w:.1f} {h_hdr:.1f} re f")
        cmds.append("0.04 0.22 0.33 RG 0.6 w")
        cmds.append(f"{margin_x:.1f} {bot_y:.1f} {usable_w:.1f} {h_hdr:.1f} re S")

        x_cur = margin_x
        cmds.append("1.00 1.00 1.00 rg")
        for idx_c, h_txt in enumerate(headers):
            cw = col_widths[idx_c]
            if idx_c > 0:
                cmds.append("0.20 0.36 0.46 RG 0.5 w")
                cmds.append(f"{x_cur:.1f} {bot_y:.1f} m {x_cur:.1f} {y_top:.1f} l S")
            cmds.append(f"BT /F2 7.5 Tf {x_cur + 5:.1f} {bot_y + 8.0:.1f} Td ({_escapar_pdf(h_txt)}) Tj ET")
            x_cur += cw
        return bot_y

    cmds_atual, y_cur = nova_pagina()
    y_cur = desenhar_cabecalho_tabela(cmds_atual, y_cur)

    for item in linhas_historico:
        dt_real = _texto_pdf_seguro(item.get("Data") or "-").strip()
        tipo_reg = _texto_pdf_seguro(item.get("Tipo") or "-").strip()
        nome_item = _texto_pdf_seguro(item.get("Item") or "-").strip()
        detalhes = _texto_pdf_seguro(item.get("Detalhes") or item.get("Status") or "-").strip()
        for emoji in ("🟢", "🟠", "🟡", "🔴", "⚪"):
            detalhes = detalhes.replace(emoji, "").strip()

        l_data = _quebrar_linhas(dt_real, 16)
        l_tipo = _quebrar_linhas(tipo_reg, 30)
        l_item = _quebrar_linhas(nome_item, 22)
        l_det = _quebrar_linhas(detalhes, 42)

        max_linhas = max(len(l_data), len(l_tipo), len(l_item), len(l_det), 1)
        row_h = max(20.0, max_linhas * 10.5 + 7.0)

        if y_cur - row_h < 45.0:
            paginas_cmds.append(cmds_atual)
            cmds_atual, y_cur = nova_pagina()
            y_cur = desenhar_cabecalho_tabela(cmds_atual, y_cur)

        bot_y = y_cur - row_h
        cmds_atual.append("1.00 1.00 1.00 rg")
        cmds_atual.append(f"{margin_x:.1f} {bot_y:.1f} {usable_w:.1f} {row_h:.1f} re f")

        cmds_atual.append("0.78 0.82 0.87 RG 0.6 w")
        cmds_atual.append(f"{margin_x:.1f} {bot_y:.1f} {usable_w:.1f} {row_h:.1f} re S")

        x_cur = margin_x
        col_linhas = [l_data, l_tipo, l_item, l_det]
        cmds_atual.append("0.15 0.19 0.25 rg")
        for idx_c, linhas_cel in enumerate(col_linhas):
            cw = col_widths[idx_c]
            if idx_c > 0:
                cmds_atual.append(f"{x_cur:.1f} {bot_y:.1f} m {x_cur:.1f} {y_cur:.1f} l S")
            for k_l, txt_l in enumerate(linhas_cel):
                ty = y_cur - 12.0 - k_l * 10.5
                cmds_atual.append(f"BT /F1 7.5 Tf {x_cur + 5:.1f} {ty:.1f} Td ({_escapar_pdf(txt_l)}) Tj ET")
            x_cur += cw

        y_cur = bot_y

    paginas_cmds.append(cmds_atual)
    return _montar_pdf_com_comandos(paginas_cmds, page_w, page_h, logo_img)


def _conteudo_dialog_troca_item(
    supabase,
    inventario: list[dict],
    categoria_item: str,
    colab_sel_id: str,
    resumo_colab: dict,
    item_dict: dict,
    qtd_req,
    dur_dias: int,
    fechar_cb,
) -> None:
    nome_colab = resumo_colab.get("colaborador", "-")
    eh_uniforme_cat = _normalizar(categoria_item) in ("uniforme", "uniformes")
    mod_classificado = _classificacao_banco(item_dict, None, eh_uniforme_item=eh_uniforme_cat)
    eh_uniforme = eh_uniforme_cat or (mod_classificado == "UNIFORME")
    rotulo_cat = "UNIFORME" if eh_uniforme else "EPI"
    nome_item_str = str(
        item_dict.get("descricao") or item_dict.get("nome_epi") or item_dict.get("nome") or rotulo_cat
    ).strip().upper()
    tam_str = str(item_dict.get("tamanho") or "").strip().upper()
    nome_exibicao = f"{nome_item_str} ({tam_str})" if (eh_uniforme and tam_str) else nome_item_str

    sku_str = str(item_dict.get("codigo_sku") or item_dict.get("sku") or "—").strip().upper()
    id_alvo = str(item_dict.get("id") or "").strip()
    hoje_dt = date.today()

    saldo_disp = _saldo_disponivel_item(inventario, categoria_item, id_alvo)
    st.caption(
        f"{rotulo_cat}: **{nome_exibicao}** (SKU: {sku_str}) — Saldo disponível no inventário: **{saldo_disp} UN.**"
    )

    chave_base = f"{rotulo_cat.lower()}_{colab_sel_id}_{id_alvo}"
    qtd_troca = st.number_input(
        "Quantidade", min_value=1, value=max(1, int(qtd_req or 1)), step=1, key=f"q_troca_{chave_base}"
    )
    data_troca = st.date_input(
        "Data da Entrega / Troca",
        value=hoje_dt,
        max_value=hoje_dt,
        format="DD/MM/YYYY",
        key=f"d_troca_{chave_base}",
    )
    motivo_troca = st.text_input(
        "Motivo / Obs.", placeholder="EX: TROCA PERIÓDICA", key=f"m_troca_{chave_base}"
    )

    modelo_escolhido = mod_classificado

    novo_venc_prev = data_troca + timedelta(days=dur_dias)
    st.caption(
        f"Durabilidade: **{dur_dias} DIAS** — Vencimento calculado pela entrega: **{novo_venc_prev.strftime('%d/%m/%Y')}**"
    )

    b1, b2 = st.columns(2)
    if b1.button("✅ Confirmar Troca", key=f"ok_troca_{chave_base}", use_container_width=True):
        if data_troca > date.today():
            st.error("NÃO É PERMITIDO INFORMAR DATA FUTURA PARA ENTREGA / TROCA.")
            return
        try:
            ok_inv, msg_inv, lote_id = _consumir_inventario_item(
                supabase, inventario, categoria_item, item_dict.get("id"), int(qtd_troca)
            )
            if not ok_inv:
                fechar_cb()
                st.session_state["msg_relatorio_colab"] = {
                    "tipo": "warning",
                    "texto": msg_inv,
                }
                st.rerun()
                return

            payload_troca = {
                "colaborador_id": colab_sel_id,
                "tipo_item": rotulo_cat,
                "inventario_id": lote_id,
                "quantidade": int(qtd_troca),
                "data_troca": str(data_troca),
                "data_entrega": str(data_troca),
                "data_vencimento": str(novo_venc_prev),
                "motivo": motivo_troca.strip().upper(),
                "observacoes": motivo_troca.strip().upper(),
                "status_impressao": "PENDENTE",
                "modelo_recibo": modelo_escolhido,
            }
            if eh_uniforme_cat:
                payload_troca["uniforme_id"] = item_dict.get("id")
            else:
                payload_troca["epi_id"] = item_dict.get("id")

            _executar_insert_fallback(
                supabase,
                "historico_trocas_epi",
                payload_troca,
                obrigatorias={"colaborador_id", "quantidade"},
            )

            fechar_cb()
            st.session_state["msg_relatorio_colab"] = {
                "tipo": "success",
                "texto": f"TROCA DE {nome_exibicao} ({int(qtd_troca)} UN.) REGISTRADA PARA {nome_colab}! {msg_inv} RECIBO PENDENTE NA TELA DE RECIBOS.",
            }
            _limpar_cache()
            st.rerun()
        except Exception as err:
            st.error(f"Erro ao registrar troca: {err}")

    if b2.button("❌ Cancelar", key=f"canc_troca_{chave_base}", use_container_width=True):
        fechar_cb()
        st.rerun()


def _conteudo_dialog_renovar(
    supabase,
    tipo_label: str,
    tabela_destino: str,
    colab_sel_id: str,
    nome_colab: str,
    item_dict: dict,
    nome_item: str,
    per_padrao: int,
    fechar_cb,
) -> None:
    chave_base = f"{tabela_destino}_{colab_sel_id}_{re.sub(r'[^a-zA-Z0-9]', '_', nome_item)}"
    hoje_dt = date.today()
    st.caption(f"{tipo_label}: **{nome_item}** (Exames e Treinamentos não geram recibo)")

    data_real = st.date_input(
        "Data de Realização / Conclusão",
        value=hoje_dt,
        max_value=hoje_dt,
        format="DD/MM/YYYY",
        key=f"d_ren_{chave_base}",
    )
    meses_val = st.number_input(
        "Validade / Período (MESES)", min_value=1, value=per_padrao, step=1, key=f"m_ren_{chave_base}"
    )
    novo_venc = _somar_meses(data_real, int(meses_val))
    st.caption(f"Período: **{int(meses_val)} MESES** — Novo vencimento: **{novo_venc.strftime('%d/%m/%Y')}**")

    b1, b2 = st.columns(2)
    if b1.button("✅ Confirmar Renovação", key=f"ok_ren_{chave_base}", use_container_width=True):
        if data_real > date.today():
            st.error("NÃO É PERMITIDO INFORMAR DATA FUTURA PARA REALIZAÇÃO / CONCLUSÃO.")
            return
        try:
            if tabela_destino == "exames_colaborador":
                payload = {
                    "colaborador_id": colab_sel_id,
                    "tipo_exame_id": item_dict.get("tipo_exame_id") or item_dict.get("id"),
                    "nome": nome_item.upper(),
                    "data_realizacao": str(data_real),
                    "data_vencimento": str(novo_venc),
                    "validade": str(novo_venc),
                    "status": "EM DIA",
                }
            else:
                payload = {
                    "colaborador_id": colab_sel_id,
                    "nome_treinamento": nome_item.upper(),
                    "tipo_treinamento": str(item_dict.get("tipo_treinamento") or nome_item).upper(),
                    "nome": nome_item.upper(),
                    "titulo": nome_item.upper(),
                    "data_realizacao": str(data_real),
                    "data_conclusao": str(data_real),
                    "data_vencimento": str(novo_venc),
                    "validade": str(novo_venc),
                    "status": "EM DIA",
                }
            _executar_insert_fallback(
                supabase,
                tabela_destino,
                payload,
                obrigatorias={"colaborador_id"},
            )
            fechar_cb()
            st.session_state["msg_relatorio_colab"] = {
                "tipo": "success",
                "texto": f"{tipo_label.upper()} '{nome_item}' RENOVADO ATÉ {novo_venc.strftime('%d/%m/%Y')}!",
            }
            _limpar_cache()
            st.rerun()
        except Exception as err:
            st.error(f"Erro ao renovar: {err}")

    if b2.button("❌ Cancelar", key=f"canc_ren_{chave_base}", use_container_width=True):
        fechar_cb()
        st.rerun()


if hasattr(st, "dialog"):
    @st.dialog("🔄 Trocar Item")
    def _modal_troca_item_global(
        supabase,
        inventario: list[dict],
        categoria_item: str,
        colab_sel_id: str,
        resumo_colab: dict,
        item_dict: dict,
        qtd_req,
        dur_dias: int,
        fechar_cb,
    ) -> None:
        _conteudo_dialog_troca_item(
            supabase, inventario, categoria_item, colab_sel_id, resumo_colab, item_dict, qtd_req, dur_dias, fechar_cb
        )

    @st.dialog("🔁 Renovar Item")
    def _modal_renovar_global(
        supabase,
        tipo_label: str,
        tabela_destino: str,
        colab_sel_id: str,
        nome_colab: str,
        item_dict: dict,
        nome_item: str,
        per_padrao: int,
        fechar_cb,
    ) -> None:
        _conteudo_dialog_renovar(
            supabase, tipo_label, tabela_destino, colab_sel_id, nome_colab, item_dict, nome_item, per_padrao, fechar_cb
        )


def render_relatorio_colaborador() -> None:
    render_cabecalho_modulo("📄 Relatório de Pendências e Vencimentos por Colaborador")

    if "msg_relatorio_colab" in st.session_state:
        msg = st.session_state.pop("msg_relatorio_colab")
        if msg.get("tipo") == "warning":
            st.warning(msg.get("texto", ""))
        else:
            st.success(msg.get("texto", ""))

    try:
        supabase = get_supabase()
    except Exception as e:
        st.error(f"Erro ao conectar com o Supabase: {e}")
        return

    colaboradores = _buscar_tabela("colaboradores")
    if not colaboradores:
        st.info("NENHUM COLABORADOR CADASTRADO.")
        return

    funcoes = _buscar_tabela("funcoes")
    cargos = _buscar_tabela("cargos")
    funcao_requisitos = _buscar_tabela("funcao_requisitos")
    epis = _buscar_tabela("epis")
    uniformes = _buscar_tabela("uniformes")
    inventario = _buscar_tabela("inventario_epi")
    historico_trocas = _buscar_tabela("historico_trocas_epi")
    tipos_exames = _buscar_tabela("tipos_exames")
    exames_colab = _buscar_tabela("exames_colaborador")
    treinamentos = _buscar_tabela("treinamentos")

    mapa_colabs = {}
    mapa_nomes_colabs = {}
    mapa_info_colabs = {}
    rotulos = []
    for c in colaboradores:
        cid = str(c.get("id") or "").strip()
        if not cid:
            continue
        mapa_colabs[cid] = c
        fid_c, nome_func_c = _resolver_funcao_colaborador(c, funcoes, cargos)
        matricula = str(c.get("matricula") or "—").strip().upper()
        status = str(c.get("status") or "ATIVO").strip().upper()
        nome_c = str(c.get("nome_completo") or c.get("nome") or "COLABORADOR").strip().upper()
        mapa_nomes_colabs[cid] = nome_c
        mapa_info_colabs[cid] = {
            "funcao_id": fid_c,
            "nome_funcao": nome_func_c,
            "matricula": matricula,
            "setor": str(c.get("setor") or c.get("centro_custo") or c.get("departamento") or "—").strip().upper(),
            "status": status,
            "admissao": _formatar_data_br(c.get("data_admissao") or c.get("admissao") or c.get("created_at")),
        }
        rotulos.append((cid, f"{nome_c} ({matricula}) — {nome_func_c} [{status}]"))

    modo_exibicao = st.radio(
        "Modo de Visualização",
        options=["Por Colaborador (Visão, Recibos e Histórico)", "Relatório por Período"],
        horizontal=True,
        label_visibility="collapsed",
        key="modo_vis_relatorio_colab",
    )

    if modo_exibicao == "Relatório por Período":
        _, col_btn_p = st.columns([5, 1])
        with col_btn_p:
            if st.button("🔄 Atualizar", key="btn_att_relatorio_per_top", use_container_width=True):
                _limpar_cache()
                st.rerun()

        st.subheader("📊 Relatório por Período")
        f1, f2, f3, f4 = st.columns([1.4, 1.8, 1.3, 1.3])
        with f1:
            cat_sel = st.selectbox(
                "Categoria",
                options=["TODAS", "EPIS", "UNIFORMES", "EXAMES", "TREINAMENTOS"],
                key="filtro_cat_periodo",
            )
        with f2:
            opcoes_colab_per = ["TODOS"] + [cid for cid, _ in rotulos]
            colab_per_sel = st.selectbox(
                "Colaborador",
                options=opcoes_colab_per,
                format_func=lambda cid: "TODOS OS COLABORADORES" if cid == "TODOS" else mapa_nomes_colabs.get(cid, cid),
                key="filtro_colab_periodo",
            )
        with f3:
            dt_ini = st.date_input("Data Inicial", value=date.today().replace(day=1), format="DD/MM/YYYY", key="dt_ini_per")
        with f4:
            dt_fim = st.date_input("Data Final", value=date.today(), format="DD/MM/YYYY", key="dt_fim_per")

        ignorar_data = st.checkbox(
            "Listar todos os itens da categoria/colaborador (ignorar filtro de data)",
            value=False,
            key="chk_ignorar_data_per",
        )

        if not ignorar_data and dt_ini > dt_fim:
            st.warning("A DATA INICIAL NÃO PODE SER MAIOR QUE A DATA FINAL.")
        else:
            base_periodo: list[dict] = []
            alvos_colab = list(mapa_nomes_colabs.keys()) if colab_per_sel == "TODOS" else [colab_per_sel]
            mapa_epis_local = {str(e.get("id") or "").strip(): e for e in epis if e.get("id") is not None}
            mapa_uniformes_local = {str(u.get("id") or "").strip(): u for u in uniformes if u.get("id") is not None}
            mapa_tipos_ex_local = {str(tx.get("id") or "").strip(): tx for tx in tipos_exames if tx.get("id") is not None}

            for cid_alvo in alvos_colab:
                info_c = mapa_info_colabs.get(cid_alvo, {})
                base_periodo.extend(
                    _montar_historico_colaborador(
                        cid_alvo,
                        mapa_nomes_colabs.get(cid_alvo, "COLABORADOR"),
                        historico_trocas,
                        exames_colab,
                        treinamentos,
                        mapa_epis_local,
                        mapa_uniformes_local,
                        mapa_tipos_ex_local,
                        setor_colab=info_c.get("setor", "—"),
                    )
                )

            filtrados_periodo = []
            for h in base_periodo:
                if cat_sel != "TODAS" and h.get("Categoria") != cat_sel:
                    continue
                if ignorar_data:
                    filtrados_periodo.append(h)
                    continue
                dt_mov = _parse_data(h.get("Data"))
                dt_venc = _parse_data(h.get("Vencimento"))
                dentro_periodo = (dt_mov is not None and dt_ini <= dt_mov <= dt_fim) or (
                    dt_venc is not None and dt_ini <= dt_venc <= dt_fim
                )
                if dentro_periodo:
                    filtrados_periodo.append(h)

            if filtrados_periodo:
                cols_per = ["Colaborador", "Categoria", "Tipo", "Item", "Data", "Vencimento", "Status", "Recibo", "Detalhes"]
                df_per = pd.DataFrame(filtrados_periodo)[[c for c in cols_per if c in filtrados_periodo[0]]]
                st.dataframe(df_per, use_container_width=True, hide_index=True)
                st.download_button(
                    label="📥 Baixar Relatório por Período (CSV)",
                    data=df_per.to_csv(index=False).encode("utf-8-sig"),
                    file_name=f"relatorio_periodo_{dt_ini.strftime('%Y%m%d')}_{dt_fim.strftime('%Y%m%d')}.csv",
                    mime="text/csv",
                    key="btn_dl_csv_periodo",
                )
            else:
                st.info("NENHUM REGISTRO ENCONTRADO PARA OS FILTROS E PERÍODO SELECIONADOS.")
        return

    col_f, col_btn = st.columns([5, 1])
    with col_btn:
        if st.button("🔄 Atualizar", key="btn_att_relatorio_colab", use_container_width=True):
            _limpar_cache()
            st.rerun()

    with col_f:
        colab_sel_id = st.selectbox(
            "Filtrar / Selecionar Colaborador",
            options=[r[0] for r in rotulos],
            format_func=lambda cid: dict(rotulos).get(cid, cid),
            key="select_colab_relatorio",
        )

    info_atual = mapa_info_colabs.get(colab_sel_id, {})
    funcao_id = info_atual.get("funcao_id")
    nome_funcao = info_atual.get("nome_funcao", "—")
    matricula = info_atual.get("matricula", "—")
    setor = info_atual.get("setor", "—")
    status = info_atual.get("status", "ATIVO")
    nome_colab = mapa_nomes_colabs.get(colab_sel_id, "—")
    admissao_str = info_atual.get("admissao", "—")

    resumo_colab = {
        "colaborador": nome_colab,
        "matricula": matricula,
        "funcao": nome_funcao,
        "setor": setor,
        "status": status,
        "admissao": admissao_str,
    }

    with st.container(border=True):
        c1, c2, c3, c4, c5 = st.columns(5)
        c1.markdown(f"**Colaborador:**  \n{nome_colab}")
        c2.markdown(f"**Função:**  \n{nome_funcao}")
        c3.markdown(f"**Matrícula:**  \n{matricula}")
        c4.markdown(f"**Setor:**  \n{setor}")
        c5.markdown(
            f"**Status:**  \n🟢 {status}" if _normalizar(status) == "ativo" else f"**Status:**  \n{status}"
        )

    req_funcao = _obter_requisito_funcao(funcao_requisitos, funcao_id, nome_funcao)
    refs_epi = _coletar_refs_por_palavra_chave(req_funcao, ("epi",))
    refs_uni = _coletar_refs_por_palavra_chave(req_funcao, ("unif",))
    refs_exame = _coletar_refs_por_palavra_chave(req_funcao, ("exame", "aso"))
    refs_trein = _coletar_refs_por_palavra_chave(req_funcao, ("trein", "curso", "nr"))

    mapa_epis = {str(e.get("id") or "").strip(): e for e in epis if e.get("id") is not None}
    mapa_uniformes = {str(u.get("id") or "").strip(): u for u in uniformes if u.get("id") is not None}
    mapa_tipos_ex = {str(tx.get("id") or "").strip(): tx for tx in tipos_exames if tx.get("id") is not None}

    historico_itens = _montar_historico_colaborador(
        colab_sel_id,
        nome_colab,
        historico_trocas,
        exames_colab,
        treinamentos,
        mapa_epis,
        mapa_uniformes,
        mapa_tipos_ex,
        setor_colab=setor,
    )
    trocas_do_colab = [
        t for t in historico_trocas if str(t.get("colaborador_id") or "").strip() == colab_sel_id
    ]
    exames_do_colab = [
        ex for ex in exames_colab if str(ex.get("colaborador_id") or "").strip() == colab_sel_id
    ]
    entregas_recibo = [h for h in historico_itens if h.get("_permite_recibo")]
    conjuntos_recibos = _agrupar_conjuntos_recibos(entregas_recibo)

    grupos_pend_parciais = [
        g for g in conjuntos_recibos
        if _resumo_status_conjunto(g["itens"])[2] in ("PENDENTE", "PARCIAL")
    ]
    qtd_pend_parciais = len(grupos_pend_parciais)

    tab1, tab2, tab3 = st.tabs([
        "👤 Visão por Colaborador",
        "🧾 Recibos",
        "🕒 Histórico do Colaborador (PDF)",
    ])

    with tab1:
        if qtd_pend_parciais > 0:
            st.warning(
                f"Existem **{qtd_pend_parciais}** conjunto(s) de recibos **pendentes ou parciais** de impressão para este colaborador."
            )

        st.subheader("🥽 EPIs")
        epis_req = _resolver_itens_catalogo(
            refs_epi, epis, ("descricao", "nome_epi", "codigo_sku", "numero_ca")
        )
        if epis_req:
            for idx, e in enumerate(epis_req):
                eid = str(e.get("id") or idx).strip()
                nome_epi_str = str(e.get("descricao") or e.get("nome_epi") or e.get("nome") or "—").strip().upper()
                dur_dias = _durabilidade_dias_item(e)
                dur_str = f"{dur_dias} {'DIA' if dur_dias == 1 else 'DIAS'}"

                trocas_deste_epi = []
                for t in trocas_do_colab:
                    t_eid = str(t.get("epi_id") or "").strip()
                    if t_eid == str(e.get("id") or "").strip():
                        dt_e = _parse_data(t.get("data_entrega") or t.get("data_troca") or t.get("created_at"))
                        if dt_e:
                            trocas_deste_epi.append((_chave_ordem_registro(t, dt_e), dt_e, t))
                trocas_deste_epi.sort(key=lambda par: par[0], reverse=True)

                if trocas_deste_epi:
                    _, dt_entrega_ref, _ = trocas_deste_epi[0]
                    dt_venc_calc = dt_entrega_ref + timedelta(days=dur_dias)
                    bol_epi, rot_epi = _indicador_vencimento(dt_venc_calc)
                    texto_entrega_epi = _formatar_data_br(dt_entrega_ref)
                    texto_venc_epi = f"{bol_epi} {_formatar_data_br(dt_venc_calc)}"
                    texto_status_epi = f"{bol_epi} {rot_epi}"
                else:
                    texto_entrega_epi = "—"
                    texto_venc_epi = "🔴 —"
                    texto_status_epi = "🔴 PENDENTE"

                qtd_req = e.get("_qtd_requisito")
                chave_modal_epi = f"abrir_troca_epi_{colab_sel_id}_{eid}_{idx}"

                def _fechar_epi(k=chave_modal_epi):
                    st.session_state[k] = False

                with st.container(border=True):
                    cols = st.columns([2.1, 1.1, 1.2, 1.9, 1.6, 1.3])
                    cols[0].markdown(f"**EPI:**  \n{nome_epi_str}")
                    cols[1].markdown(f"**Durabilidade:**  \n{dur_str}")
                    cols[2].markdown(f"**Entrega:**  \n{texto_entrega_epi}")
                    cols[3].markdown(f"**Vencimento:**  \n{texto_venc_epi}")
                    cols[4].markdown(f"**Status:**  \n{texto_status_epi}")

                    if cols[5].button("🔄 Trocar", key=f"btn_{chave_modal_epi}", use_container_width=True):
                        st.session_state[chave_modal_epi] = True

                    if st.session_state.get(chave_modal_epi, False):
                        if hasattr(st, "dialog"):
                            _modal_troca_item_global(
                                supabase, inventario, "EPI", colab_sel_id, resumo_colab, e, qtd_req, dur_dias, _fechar_epi
                            )
                        else:
                            with st.container(border=True):
                                _conteudo_dialog_troca_item(
                                    supabase, inventario, "EPI", colab_sel_id, resumo_colab, e, qtd_req, dur_dias, _fechar_epi
                                )
        else:
            st.info("NENHUM EPI VINCULADO À FUNÇÃO DESTE COLABORADOR.")

        st.subheader("👕 Uniformes")
        unis_req = _resolver_itens_catalogo(
            refs_uni, uniformes, ("descricao", "nome", "codigo_sku")
        )
        if unis_req:
            for idx, u in enumerate(unis_req):
                uid = str(u.get("id") or idx).strip()
                nome_u_str = str(u.get("descricao") or u.get("nome") or "—").strip().upper()
                tam_u_str = str(u.get("tamanho") or "").strip().upper()
                rotulo_u = f"{nome_u_str} ({tam_u_str})" if tam_u_str else nome_u_str
                dur_dias_u = _durabilidade_dias_item(u)
                dur_str_u = f"{dur_dias_u} {'DIA' if dur_dias_u == 1 else 'DIAS'}"

                trocas_deste_u = []
                for t in trocas_do_colab:
                    if _lote_pertence_ao_item(t, "UNIFORME", str(u.get("id") or "").strip()):
                        dt_e = _parse_data(t.get("data_entrega") or t.get("data_troca") or t.get("created_at"))
                        if dt_e:
                            trocas_deste_u.append((_chave_ordem_registro(t, dt_e), dt_e, t))
                trocas_deste_u.sort(key=lambda par: par[0], reverse=True)

                if trocas_deste_u:
                    _, dt_entrega_ref_u, _ = trocas_deste_u[0]
                    dt_venc_calc_u = dt_entrega_ref_u + timedelta(days=dur_dias_u)
                    bol_u, rot_u = _indicador_vencimento(dt_venc_calc_u)
                    texto_entrega_u = _formatar_data_br(dt_entrega_ref_u)
                    texto_venc_u = f"{bol_u} {_formatar_data_br(dt_venc_calc_u)}"
                    texto_status_u = f"{bol_u} {rot_u}"
                else:
                    texto_entrega_u = "—"
                    texto_venc_u = "🔴 —"
                    texto_status_u = "🔴 PENDENTE"

                qtd_req_u = u.get("_qtd_requisito")
                chave_modal_u = f"abrir_troca_uni_{colab_sel_id}_{uid}_{idx}"

                def _fechar_u(k=chave_modal_u):
                    st.session_state[k] = False

                with st.container(border=True):
                    cols = st.columns([2.1, 1.1, 1.2, 1.9, 1.6, 1.3])
                    cols[0].markdown(f"**Uniforme:**  \n{rotulo_u}")
                    cols[1].markdown(f"**Durabilidade:**  \n{dur_str_u}")
                    cols[2].markdown(f"**Entrega:**  \n{texto_entrega_u}")
                    cols[3].markdown(f"**Vencimento:**  \n{texto_venc_u}")
                    cols[4].markdown(f"**Status:**  \n{texto_status_u}")

                    if cols[5].button("🔄 Trocar", key=f"btn_{chave_modal_u}", use_container_width=True):
                        st.session_state[chave_modal_u] = True

                    if st.session_state.get(chave_modal_u, False):
                        if hasattr(st, "dialog"):
                            _modal_troca_item_global(
                                supabase, inventario, "UNIFORME", colab_sel_id, resumo_colab, u, qtd_req_u, dur_dias_u, _fechar_u
                            )
                        else:
                            with st.container(border=True):
                                _conteudo_dialog_troca_item(
                                    supabase, inventario, "UNIFORME", colab_sel_id, resumo_colab, u, qtd_req_u, dur_dias_u, _fechar_u
                                )
        else:
            st.info("NENHUM UNIFORME VINCULADO À FUNÇÃO DESTE COLABORADOR.")

        st.subheader("📋 Exames")
        exames_req = _resolver_itens_catalogo(
            refs_exame,
            tipos_exames,
            ("nome", "nome_exame", "tipo_exame", "descricao"),
            manter_nao_encontrados=True,
        )

        exames_ordenados = sorted(
            exames_do_colab,
            key=lambda x: _chave_ordem_registro(
                x, _parse_data(x.get("data_realizacao") or x.get("data_exame") or x.get("data_aso") or x.get("created_at"))
            ),
            reverse=True,
        )

        linhas_exames_exibir: list[dict] = []
        for ex in exames_ordenados:
            tx_id = str(ex.get("tipo_exame_id") or ex.get("exame_id") or "").strip()
            tx_info = mapa_tipos_ex.get(tx_id, {})
            combinado = {**tx_info, **ex}
            combinado["Exame"] = _nome_exame(combinado)
            combinado["_realizado_colab"] = True
            linhas_exames_exibir.append(combinado)

        for tx in exames_req:
            tx_id = str(tx.get("id") or "").strip()
            nome_tx = _nome_exame(tx)
            ja_existe = any(
                (tx_id and str(l.get("tipo_exame_id") or l.get("exame_id") or l.get("id") or "").strip() == tx_id)
                or (_normalizar(l.get("Exame")) == _normalizar(nome_tx) and nome_tx != "—")
                for l in linhas_exames_exibir
            )
            if not ja_existe:
                copia = dict(tx)
                copia["Exame"] = nome_tx
                copia["_realizado_colab"] = False
                copia.pop("data_realizacao", None)
                copia.pop("data_exame", None)
                copia.pop("data_aso", None)
                copia.pop("data_vencimento", None)
                copia.pop("proximo_vencimento", None)
                copia.pop("validade", None)
                copia["status"] = "PENDENTE"
                linhas_exames_exibir.append(copia)

        if linhas_exames_exibir:
            for idx, ex_item in enumerate(linhas_exames_exibir):
                ex_id = str(ex_item.get("tipo_exame_id") or ex_item.get("id") or idx).strip()
                nome_ex = str(ex_item.get("Exame") or _nome_exame(ex_item)).upper()
                per_raw = (
                    ex_item.get("periodicidade_meses")
                    or ex_item.get("validade_meses")
                    or ex_item.get("periodicidade")
                )
                per_str = _formatar_periodo_meses(per_raw)

                if ex_item.get("_realizado_colab"):
                    dt_real_str = _formatar_data_br(
                        ex_item.get("data_realizacao") or ex_item.get("data_exame") or ex_item.get("data_aso")
                    )
                    venc_raw = ex_item.get("data_vencimento") or ex_item.get("proximo_vencimento") or ex_item.get("validade")
                    dt_venc_str = _formatar_data_br(venc_raw)
                    bol_ex, rot_ex = _indicador_vencimento(venc_raw)
                    status_ex = str(ex_item.get("status") or ex_item.get("resultado") or rot_ex).upper()
                else:
                    dt_real_str = "—"
                    dt_venc_str = "—"
                    bol_ex = "🔴"
                    status_ex = "PENDENTE"

                chave_modal_ex = f"abrir_ren_exame_{colab_sel_id}_{ex_id}_{idx}"

                def _fechar_ex(k=chave_modal_ex):
                    st.session_state[k] = False

                try:
                    per_padrao = max(1, int(float(per_raw))) if per_raw is not None else 12
                except Exception:
                    per_padrao = 12

                with st.container(border=True):
                    cols = st.columns([2.1, 1.1, 1.2, 1.9, 1.6, 1.3])
                    cols[0].markdown(f"**Exame:**  \n{nome_ex}")
                    cols[1].markdown(f"**Período:**  \n{per_str}")
                    cols[2].markdown(f"**Realização:**  \n{dt_real_str}")
                    cols[3].markdown(f"**Vencimento:**  \n{bol_ex} {dt_venc_str}")
                    cols[4].markdown(f"**Status:**  \n{bol_ex} {status_ex}")

                    if cols[5].button("🔁 Renovar", key=f"btn_{chave_modal_ex}", use_container_width=True):
                        st.session_state[chave_modal_ex] = True

                    if st.session_state.get(chave_modal_ex, False):
                        if hasattr(st, "dialog"):
                            _modal_renovar_global(
                                supabase, "Exame", "exames_colaborador", colab_sel_id, nome_colab, ex_item, nome_ex, per_padrao, _fechar_ex
                            )
                        else:
                            with st.container(border=True):
                                _conteudo_dialog_renovar(
                                    supabase, "Exame", "exames_colaborador", colab_sel_id, nome_colab, ex_item, nome_ex, per_padrao, _fechar_ex
                                )
        else:
            st.info("NENHUM EXAME VINCULADO À FUNÇÃO DESTE COLABORADOR.")

        st.subheader("🎓 Treinamentos")
        trein_vinculados_colab = sorted(
            [
                tr for tr in treinamentos
                if str(tr.get("colaborador_id") or "").strip() == colab_sel_id
            ],
            key=lambda x: _chave_ordem_registro(
                x, _parse_data(x.get("data_realizacao") or x.get("data_conclusao") or x.get("data_vencimento") or x.get("validade"))
            ),
            reverse=True,
        )
        trein_vinculados_funcao = []
        for tr in treinamentos:
            if str(tr.get("colaborador_id") or "").strip():
                continue
            tr_fid = str(tr.get("funcao_id") or tr.get("cargo_id") or "").strip()
            tr_fnome = _normalizar(tr.get("funcao") or tr.get("cargo") or tr.get("nome_funcao") or tr.get("nome_cargo"))
            if (funcao_id and tr_fid and tr_fid == funcao_id) or (
                nome_funcao and nome_funcao != "—" and tr_fnome and tr_fnome == _normalizar(nome_funcao)
            ):
                trein_vinculados_funcao.append(tr)

        trein_req = _resolver_itens_catalogo(
            refs_trein,
            treinamentos,
            ("nome_treinamento", "nome", "titulo", "curso", "tipo_treinamento", "descricao"),
            manter_nao_encontrados=True,
        )

        linhas_trein_exibir: list[dict] = []
        vistos_trein: set[str] = set()

        for tr in trein_vinculados_colab:
            nome_tr = _nome_treinamento(tr)
            chave_tr = _normalizar(nome_tr) if nome_tr != "—" else str(tr.get("id") or id(tr))
            if chave_tr in vistos_trein:
                continue
            vistos_trein.add(chave_tr)
            copia = dict(tr)
            copia["Treinamento"] = nome_tr
            tem_data_tr = bool(
                _parse_data(tr.get("data_realizacao") or tr.get("data_conclusao"))
                or _parse_data(tr.get("data_vencimento") or tr.get("validade"))
            )
            copia["_realizado_colab"] = tem_data_tr
            if not tem_data_tr:
                copia["status"] = "PENDENTE"
            linhas_trein_exibir.append(copia)

        for tr in list(trein_vinculados_funcao) + list(trein_req):
            nome_tr = _nome_treinamento(tr)
            chave_tr = _normalizar(nome_tr) if nome_tr != "—" else str(tr.get("id") or id(tr))
            if chave_tr in vistos_trein:
                continue
            vistos_trein.add(chave_tr)
            copia = dict(tr)
            copia["Treinamento"] = nome_tr
            copia["_realizado_colab"] = False
            copia.pop("data_realizacao", None)
            copia.pop("data_conclusao", None)
            copia.pop("data_vencimento", None)
            copia.pop("validade", None)
            copia["status"] = "PENDENTE"
            linhas_trein_exibir.append(copia)

        if linhas_trein_exibir:
            for idx, tr_item in enumerate(linhas_trein_exibir):
                tr_id = str(tr_item.get("id") or idx).strip()
                nome_tr = str(tr_item.get("Treinamento") or _nome_treinamento(tr_item)).upper()
                per_tr_str = _formatar_periodo_meses(tr_item.get("validade_meses") or tr_item.get("periodicidade_meses"))

                if tr_item.get("_realizado_colab"):
                    real_tr_str = _formatar_data_br(tr_item.get("data_realizacao") or tr_item.get("data_conclusao"))
                    venc_raw_tr = tr_item.get("data_vencimento") or tr_item.get("validade")
                    venc_tr_str = _formatar_data_br(venc_raw_tr)
                    bol_tr, rot_tr = _indicador_vencimento(venc_raw_tr)
                    status_tr = str(tr_item.get("status") or rot_tr).upper()
                else:
                    real_tr_str = "—"
                    venc_tr_str = "—"
                    bol_tr = "🔴"
                    status_tr = "PENDENTE"

                chave_modal_tr = f"abrir_ren_trein_{colab_sel_id}_{tr_id}_{idx}"

                def _fechar_tr(k=chave_modal_tr):
                    st.session_state[k] = False

                try:
                    per_trein_padrao = max(1, int(float(tr_item.get("validade_meses") or 12)))
                except Exception:
                    per_trein_padrao = 12

                with st.container(border=True):
                    cols = st.columns([2.1, 1.1, 1.2, 1.9, 1.6, 1.3])
                    cols[0].markdown(f"**Treinamento:**  \n{nome_tr}")
                    cols[1].markdown(f"**Período:**  \n{per_tr_str}")
                    cols[2].markdown(f"**Realização:**  \n{real_tr_str}")
                    cols[3].markdown(f"**Vencimento:**  \n{bol_tr} {venc_tr_str}")
                    cols[4].markdown(f"**Status:**  \n{bol_tr} {status_tr}")

                    if cols[5].button("🔁 Renovar", key=f"btn_{chave_modal_tr}", use_container_width=True):
                        st.session_state[chave_modal_tr] = True

                    if st.session_state.get(chave_modal_tr, False):
                        if hasattr(st, "dialog"):
                            _modal_renovar_global(
                                supabase, "Treinamento", "treinamentos", colab_sel_id, nome_colab, tr_item, nome_tr, per_trein_padrao, _fechar_tr
                            )
                        else:
                            with st.container(border=True):
                                _conteudo_dialog_renovar(
                                    supabase, "Treinamento", "treinamentos", colab_sel_id, nome_colab, tr_item, nome_tr, per_trein_padrao, _fechar_tr
                                )
        else:
            st.info("NENHUM TREINAMENTO CADASTRADO OU VINCULADO.")

    with tab2:
        st.subheader("🧾 Recibos por Conjunto de Ações")
        st.caption(
            "Agrupado por conjunto de ações (lote/data) para **EPIs** e **Uniformes**. "
            "Exames e treinamentos não geram recibo."
        )

        if conjuntos_recibos:
            filtro_status_rec = st.radio(
                "Status de impressão",
                options=["TODOS", "🔴 PENDENTES", "🟠 PARCIAIS", "🟢 IMPRESSOS"],
                horizontal=True,
                key=f"filtro_status_rec_{colab_sel_id}",
            )

            for idx_g, grupo in enumerate(conjuntos_recibos):
                itens_g = grupo["itens"]
                bol_grupo, rot_grupo, estado_grupo = _resumo_status_conjunto(itens_g)

                if filtro_status_rec == "🔴 PENDENTES" and estado_grupo != "PENDENTE":
                    continue
                if filtro_status_rec == "🟠 PARCIAIS" and estado_grupo != "PARCIAL":
                    continue
                if filtro_status_rec == "🟢 IMPRESSOS" and estado_grupo != "IMPRESSO":
                    continue

                with st.container(border=True):
                    h_col1, h_col2, h_col3 = st.columns([3.0, 1.5, 1.5])
                    h_col1.markdown(f"### {bol_grupo} {grupo['titulo']}")
                    h_col2.markdown(f"**Status:**  \n{bol_grupo} {rot_grupo}")
                    h_col3.markdown(f"**Itens no conjunto:**  \n{len(itens_g)}")

                    epis_marcados_padrao: list[dict] = []
                    epis_marcados_frio: list[dict] = []
                    uniformes_marcados: list[dict] = []
                    trocas_selecionadas: list[dict] = []

                    for idx_i, it in enumerate(itens_g):
                        t_raw = it.get("_troca_raw") or {}
                        t_id = str(t_raw.get("id") or f"{idx_g}_{idx_i}").strip()
                        mod_class = it.get("_modelo_classificado") or _classificacao_banco(
                            it.get("_item_dict") or {},
                            t_raw,
                            eh_uniforme_item=(it.get("Categoria") == "UNIFORMES"),
                        )
                        st_imp = _obter_status_impressao(t_raw)
                        bol_item = "🟢" if st_imp == "IMPRESSO" else "🔴"

                        if mod_class == "CAMARA_FRIA":
                            rotulo_mod = "Câmara Fria"
                        elif mod_class == "PADRAO":
                            rotulo_mod = "Ficha de EPI Normal"
                        else:
                            rotulo_mod = "Uniforme"

                        c_chk, c_desc, c_mod, c_st = st.columns([0.55, 2.75, 1.9, 1.1])
                        marcado = c_chk.checkbox(
                            "Selecionar",
                            value=(st_imp == "PENDENTE"),
                            label_visibility="collapsed",
                            key=f"chk_rec_{colab_sel_id}_{grupo['chave']}_{t_id}_{idx_i}",
                        )
                        c_desc.markdown(
                            f"**{it.get('Item')}** ({it.get('Categoria')})  \n"
                            f"{it.get('Detalhes')}"
                        )
                        c_mod.markdown(f"**Modelo:**  \n{rotulo_mod}")

                        if marcado:
                            if mod_class == "CAMARA_FRIA":
                                epis_marcados_frio.append(it)
                            elif mod_class == "PADRAO":
                                epis_marcados_padrao.append(it)
                            else:
                                uniformes_marcados.append(it)
                            trocas_selecionadas.append(t_raw)

                        c_st.markdown(f"**Recibo:**  \n{bol_item} {st_imp}")

                    st.markdown("---")
                    dt_grupo = grupo.get("data_ref") or date.today()
                    acoes_pdf: list[tuple[str, bytes, str, str, list[dict]]] = []

                    if epis_marcados_padrao:
                        acoes_pdf.append((
                            f"📄 EPI Normal ({len(epis_marcados_padrao)})",
                            _gerar_pdf_recibo_entrega_bytes(
                                categoria="EPI",
                                modelo_epi="PADRAO",
                                resumo_colab=resumo_colab,
                                item_nome=epis_marcados_padrao[0].get("Item", "EPI"),
                                quantidade=int(epis_marcados_padrao[0].get("_qtd") or 1),
                                data_entrega=dt_grupo,
                                ca_epi=str(epis_marcados_padrao[0].get("_ca") or "—"),
                                lista_itens_multiplos=epis_marcados_padrao,
                            ),
                            f"recibo_epi_normal_{dt_grupo.strftime('%Y%m%d')}.pdf",
                            f"dl_epi_norm_{colab_sel_id}_{grupo['chave']}_{idx_g}",
                            epis_marcados_padrao,
                        ))

                    if epis_marcados_frio:
                        acoes_pdf.append((
                            f"❄️ Câmara Fria ({len(epis_marcados_frio)})",
                            _gerar_pdf_recibo_entrega_bytes(
                                categoria="EPI",
                                modelo_epi="CAMARA_FRIA",
                                resumo_colab=resumo_colab,
                                item_nome=epis_marcados_frio[0].get("Item", "EPI"),
                                quantidade=int(epis_marcados_frio[0].get("_qtd") or 1),
                                data_entrega=dt_grupo,
                                ca_epi=str(epis_marcados_frio[0].get("_ca") or "—"),
                                lista_itens_multiplos=epis_marcados_frio,
                            ),
                            f"recibo_camara_fria_{dt_grupo.strftime('%Y%m%d')}.pdf",
                            f"dl_epi_frio_{colab_sel_id}_{grupo['chave']}_{idx_g}",
                            epis_marcados_frio,
                        ))

                    if uniformes_marcados:
                        acoes_pdf.append((
                            f"👕 Uniforme ({len(uniformes_marcados)})",
                            _gerar_pdf_recibo_entrega_bytes(
                                categoria="UNIFORME",
                                modelo_epi="UNIFORME",
                                resumo_colab=resumo_colab,
                                item_nome=uniformes_marcados[0].get("Item", "UNIFORME"),
                                quantidade=int(uniformes_marcados[0].get("_qtd") or 1),
                                data_entrega=dt_grupo,
                                sku_item=str(uniformes_marcados[0].get("_sku") or "—"),
                                lista_itens_multiplos=uniformes_marcados,
                            ),
                            f"recibo_uniforme_{dt_grupo.strftime('%Y%m%d')}.pdf",
                            f"dl_uni_{colab_sel_id}_{grupo['chave']}_{idx_g}",
                            uniformes_marcados,
                        ))

                    def _confirmar_tipo_recibo(itens_do_tipo: list[dict], rotulo_tipo: str, pdf_b: bytes, arq_n: str) -> None:
                        for idx_t, it_t in enumerate(itens_do_tipo):
                            tr_t = it_t.get("_troca_raw") or {}
                            _marcar_status_impressao(supabase, tr_t, "IMPRESSO")
                            t_id_t = str(tr_t.get("id") or f"{idx_g}_{idx_t}").strip()
                            st.session_state[f"chk_rec_{colab_sel_id}_{grupo['chave']}_{t_id_t}_{idx_t}"] = False
                        _limpar_cache()

                    total_cols = max(1, len(acoes_pdf) + 1)
                    cols_acao = st.columns(total_cols)
                    for idx_a, (rot_btn, pdf_b, arq_n, k_btn, itens_tipo) in enumerate(acoes_pdf):
                        cols_acao[idx_a].download_button(
                            label=rot_btn,
                            data=pdf_b,
                            file_name=arq_n,
                            mime="application/pdf",
                            key=k_btn,
                            use_container_width=True,
                            on_click=_confirmar_tipo_recibo,
                            args=(itens_tipo, rot_btn, pdf_b, arq_n),
                        )

                    def _marcar_selecionados_impressos(trocas_sel: list[dict]) -> None:
                        for idx_s, tr_s in enumerate(trocas_sel):
                            _marcar_status_impressao(supabase, tr_s, "IMPRESSO")
                            t_id_s = str(tr_s.get("id") or f"{idx_g}_{idx_s}").strip()
                            st.session_state[f"chk_rec_{colab_sel_id}_{grupo['chave']}_{t_id_s}_{idx_s}"] = False
                        _limpar_cache()

                    def _marcar_todos_pendentes(itens_todos: list[dict]) -> None:
                        for idx_p, it_p in enumerate(itens_todos):
                            tr_p = it_p.get("_troca_raw") or {}
                            _marcar_status_impressao(supabase, tr_p, "PENDENTE")
                            t_id_p = str(tr_p.get("id") or f"{idx_g}_{idx_p}").strip()
                            st.session_state[f"chk_rec_{colab_sel_id}_{grupo['chave']}_{t_id_p}_{idx_p}"] = True
                        _limpar_cache()

                    idx_st_btn = len(acoes_pdf)
                    if estado_grupo != "IMPRESSO":
                        cols_acao[idx_st_btn].button(
                            "🟢 Marcar Impresso",
                            key=f"btn_imp_grupo_{colab_sel_id}_{grupo['chave']}_{idx_g}",
                            use_container_width=True,
                            on_click=_marcar_selecionados_impressos,
                            args=(trocas_selecionadas,),
                        )
                    else:
                        cols_acao[idx_st_btn].button(
                            "🔴 Marcar Pendente",
                            key=f"btn_pend_grupo_{colab_sel_id}_{grupo['chave']}_{idx_g}",
                            use_container_width=True,
                            on_click=_marcar_todos_pendentes,
                            args=(itens_g,),
                        )
        else:
            st.info("NENHUMA ENTREGA DE EPI OU UNIFORME REGISTRADA PARA GERAÇÃO DE RECIBO.")

    with tab3:
        st.subheader("🕒 Histórico do Colaborador")
        if historico_itens:
            cols_hist = ["Tipo", "Item", "Data", "Vencimento", "Status", "Recibo", "Detalhes"]
            df_hist = pd.DataFrame(historico_itens)[[c for c in cols_hist if c in historico_itens[0]]]
            st.dataframe(df_hist, use_container_width=True, hide_index=True)

            pdf_bytes = _gerar_pdf_auditoria_bytes(
                resumo_colab=resumo_colab,
                linhas_historico=historico_itens,
            )

            nome_arquivo = f"auditoria_sst_{matricula if matricula != '—' else _normalizar(nome_colab).replace(' ', '_')}.pdf"
            st.download_button(
                label="📥 Baixar Relatório Geral em PDF",
                data=pdf_bytes,
                file_name=nome_arquivo,
                mime="application/pdf",
                key="btn_baixar_pdf_colab",
            )
        else:
            st.info("NENHUM HISTÓRICO DE TROCA DE EPI / UNIFORME, EXAME OU TREINAMENTO REGISTRADO PARA ESTE COLABORADOR.")


render_relatorios = render_relatorio_colaborador
