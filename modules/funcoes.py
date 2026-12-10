import pandas as pd
import streamlit as st

from database import get_supabase
from ui_components import render_cabecalho_modulo

CHAVE_MSG_CARGO = "msg_feedback_cargo"


def _para_maiusculo(texto: str | None) -> str:
    return " ".join(str(texto or "").strip().upper().split())


@st.cache_data(ttl=60, show_spinner=False)
def _buscar_funcoes() -> list[dict]:
    supabase = get_supabase()
    res = (
        supabase.table("funcoes")
        .select(
            "id, nome_funcao, cbo, setor_padrao, descricao_atividades, "
            "riscos_principais, ativo, created_at"
        )
        .order("nome_funcao")
        .execute()
    )
    return res.data or []


def _exibir_mensagem_pendente() -> None:
    msg_info = st.session_state.pop(CHAVE_MSG_CARGO, None)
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


def render_funcoes() -> None:
    render_cabecalho_modulo("💼 Cadastro de Cargos")
    _exibir_mensagem_pendente()

    try:
        supabase = get_supabase()
    except Exception as e:
        st.error(f"Erro ao conectar com o Supabase: {e}")
        return

    tab1, tab2, tab3 = st.tabs([
        "Cargos Cadastrados",
        "➕ Cadastrar Novo Cargo",
        "✏️ Editar / Excluir Cargo",
    ])

    dados = []
    try:
        dados = _buscar_funcoes()
    except Exception as e:
        st.error(f"Erro ao carregar cargos: {e}")

    with tab1:
        col_titulo, col_acao = st.columns([4, 1])
        with col_titulo:
            st.subheader("Cargos da Empresa")
        with col_acao:
            if st.button("🔄 Atualizar lista", key="btn_atualizar_funcoes", use_container_width=True):
                _buscar_funcoes.clear()
                st.rerun()

        if dados:
            df = pd.DataFrame(dados)
            if "ativo" in df.columns:
                df["ativo"] = df["ativo"].map(lambda v: "ATIVO" if bool(v) else "INATIVO")

            colunas_desejadas = [
                "nome_funcao",
                "cbo",
                "setor_padrao",
                "descricao_atividades",
                "riscos_principais",
                "ativo",
            ]
            colunas_existentes = [c for c in colunas_desejadas if c in df.columns]

            for col in colunas_existentes:
                if col != "ativo":
                    df[col] = df[col].map(lambda v: _para_maiusculo(v) if v is not None else "")

            df_exibir = df[colunas_existentes].rename(
                columns={
                    "nome_funcao": "Cargo / Função",
                    "cbo": "CBO",
                    "setor_padrao": "Setor Padrão",
                    "descricao_atividades": "Descrição das Atividades",
                    "riscos_principais": "Riscos Principais",
                    "ativo": "Status",
                }
            )
            st.dataframe(df_exibir, use_container_width=True, hide_index=True)
        else:
            st.info("Nenhum cargo cadastrado até o momento.")

    with tab2:
        st.subheader("Novo Cargo")
        with st.form("form_cadastro_funcao", clear_on_submit=True):
            c1, c2, c3 = st.columns(3)
            with c1:
                nome_funcao = st.text_input(
                    "Nome do Cargo / Função *",
                    placeholder="Ex: Gerente, Operador de Empilhadeira",
                )
            with c2:
                cbo = st.text_input(
                    "Código CBO",
                    placeholder="Ex: 7822-20",
                )
            with c3:
                setor_padrao = st.text_input(
                    "Setor / Área Padrão",
                    placeholder="Ex: Armazém / Expedição / Gestão",
                )

            c4, c5 = st.columns(2)
            with c4:
                descricao_atividades = st.text_area(
                    "Descrição das Atividades",
                    placeholder="Principais rotinas e responsabilidades do cargo...",
                )
            with c5:
                riscos_principais = st.text_area(
                    "Riscos Ocupacionais Principais",
                    placeholder="Ex: Ruído, movimentação de cargas, atropelamento/colisão...",
                )

            ativo = st.checkbox("Cargo ativo", value=True)
            submitted = st.form_submit_button("💾 Salvar Cargo")

            if submitted:
                if not nome_funcao.strip():
                    st.warning("Informe o nome do cargo (*).")
                else:
                    try:
                        nova_funcao = {
                            "nome_funcao": _para_maiusculo(nome_funcao),
                            "cbo": _para_maiusculo(cbo),
                            "setor_padrao": _para_maiusculo(setor_padrao),
                            "descricao_atividades": _para_maiusculo(descricao_atividades),
                            "riscos_principais": _para_maiusculo(riscos_principais),
                            "ativo": bool(ativo),
                        }
                        supabase.table("funcoes").insert(nova_funcao).execute()
                        _buscar_funcoes.clear()
                        st.session_state[CHAVE_MSG_CARGO] = {
                            "tipo": "success",
                            "texto": "Cargo cadastrado com sucesso!",
                        }
                        st.rerun()
                    except Exception as e:
                        st.error(f"Erro ao salvar cargo no Supabase: {e}")

    with tab3:
        st.subheader("Editar ou Excluir Cargo")
        if not dados:
            st.info("Nenhum cargo cadastrado para editar ou excluir.")
        else:
            mapa_cargos = {}
            opcoes_ids = []
            for item in dados:
                cid_raw = item.get("id")
                if cid_raw is None:
                    continue
                chave_c = str(cid_raw)
                mapa_cargos[chave_c] = item
                opcoes_ids.append(chave_c)

            def _fmt_cargo(chave: str) -> str:
                obj = mapa_cargos.get(chave, {})
                nome = _para_maiusculo(obj.get("nome_funcao")) or "CARGO"
                cbo_v = _para_maiusculo(obj.get("cbo"))
                setor_v = _para_maiusculo(obj.get("setor_padrao"))
                det = " • ".join([p for p in (cbo_v, setor_v) if p])
                return f"{nome} ({det})" if det else nome

            cargo_sel_chave = st.selectbox(
                "Selecione o Cargo",
                options=opcoes_ids,
                format_func=_fmt_cargo,
                key="select_cargo_editar_excluir",
            )
            cargo_atual = mapa_cargos.get(cargo_sel_chave, {})

            with st.form(f"form_editar_cargo_{cargo_sel_chave}"):
                c1, c2, c3 = st.columns(3)
                with c1:
                    ed_nome = st.text_input(
                        "Nome do Cargo / Função *",
                        value=_para_maiusculo(cargo_atual.get("nome_funcao")),
                        key=f"ed_cargo_nome_{cargo_sel_chave}",
                    )
                with c2:
                    ed_cbo = st.text_input(
                        "Código CBO",
                        value=_para_maiusculo(cargo_atual.get("cbo")),
                        key=f"ed_cargo_cbo_{cargo_sel_chave}",
                    )
                with c3:
                    ed_setor = st.text_input(
                        "Setor / Área Padrão",
                        value=_para_maiusculo(cargo_atual.get("setor_padrao")),
                        key=f"ed_cargo_setor_{cargo_sel_chave}",
                    )

                c4, c5 = st.columns(2)
                with c4:
                    ed_desc = st.text_area(
                        "Descrição das Atividades",
                        value=_para_maiusculo(cargo_atual.get("descricao_atividades")),
                        key=f"ed_cargo_desc_{cargo_sel_chave}",
                    )
                with c5:
                    ed_riscos = st.text_area(
                        "Riscos Ocupacionais Principais",
                        value=_para_maiusculo(cargo_atual.get("riscos_principais")),
                        key=f"ed_cargo_riscos_{cargo_sel_chave}",
                    )

                ed_ativo = st.checkbox(
                    "Cargo ativo",
                    value=bool(cargo_atual.get("ativo", True)),
                    key=f"ed_cargo_ativo_{cargo_sel_chave}",
                )

                col_sal, col_exc = st.columns(2)
                salvar_ed = col_sal.form_submit_button("💾 Salvar Alterações", type="primary", use_container_width=True)
                excluir_ed = col_exc.form_submit_button("🗑️ Excluir Cargo", use_container_width=True)

            if salvar_ed:
                if not ed_nome.strip():
                    st.warning("Informe o nome do cargo (*).")
                else:
                    try:
                        payload_upd = {
                            "nome_funcao": _para_maiusculo(ed_nome),
                            "cbo": _para_maiusculo(ed_cbo),
                            "setor_padrao": _para_maiusculo(ed_setor),
                            "descricao_atividades": _para_maiusculo(ed_desc),
                            "riscos_principais": _para_maiusculo(ed_riscos),
                            "ativo": bool(ed_ativo),
                        }
                        res_upd = supabase.table("funcoes").update(payload_upd).eq("id", cargo_atual.get("id")).execute()
                        if getattr(res_upd, "data", None) is not None and len(res_upd.data) == 0:
                            raise RuntimeError("Nenhuma linha alterada em 'funcoes' (verifique ID ou políticas RLS).")
                        _buscar_funcoes.clear()
                        st.session_state[CHAVE_MSG_CARGO] = {
                            "tipo": "success",
                            "texto": "Cargo atualizado com sucesso!",
                        }
                        st.rerun()
                    except Exception as e:
                        st.error(f"Erro ao atualizar cargo no Supabase: {e}")

            if excluir_ed:
                try:
                    res_del = supabase.table("funcoes").delete().eq("id", cargo_atual.get("id")).execute()
                    if getattr(res_del, "data", None) is not None and len(res_del.data) == 0:
                        raise RuntimeError("Nenhum registro excluído em 'funcoes' (verifique políticas RLS).")
                    _buscar_funcoes.clear()
                    st.session_state[CHAVE_MSG_CARGO] = {
                        "tipo": "success",
                        "texto": "Cargo excluído com sucesso!",
                    }
                    st.rerun()
                except Exception as e:
                    st.error(f"Erro ao excluir cargo no Supabase: {e}")


render_funcoes = render_funcoes
