import hashlib
import os
import secrets
import pandas as pd
import streamlit as st

from database import get_supabase

SALT_PADRAO = "globex_sst_2026"
CHAVE_SESSAO_USUARIO = "sst_usuario_logado"
CHAVE_MSG_AUTH = "msg_feedback_auth"


def gerar_hash_senha(senha: str, salt: str | None = None) -> str:
    salt_uso = salt or secrets.token_hex(8)
    digest = hashlib.sha256(f"{salt_uso}:{senha}".encode("utf-8")).hexdigest()
    return f"{salt_uso}:{digest}"


def verificar_senha(senha_digitada: str, hash_armazenado: str) -> bool:
    if not hash_armazenado or ":" not in hash_armazenado:
        return False
    salt, _ = hash_armazenado.split(":", 1)
    return secrets.compare_digest(gerar_hash_senha(senha_digitada, salt), hash_armazenado)


def _encontrar_caminho_logo() -> str | None:
    candidatos = [
        "Logo.png",
        "logo.png",
        os.path.join("assets", "Logo.png"),
        os.path.join("assets", "logo.png"),
        os.path.join("images", "Logo.png"),
        os.path.join("images", "logo.png"),
    ]
    for caminho in candidatos:
        if os.path.isfile(caminho):
            return caminho
    return None


def _autenticar_credenciais(usuario: str, senha: str) -> tuple[bool, dict | str]:
    user_limpo = str(usuario or "").strip().lower()
    senha_limpa = str(senha or "")

    if not user_limpo or not senha_limpa:
        return False, "Informe o usuário e a senha."

    try:
        supabase = get_supabase()
        res = (
            supabase.table("usuarios_sst")
            .select("id, usuario, nome_exibicao, senha_hash, ativo")
            .eq("usuario", user_limpo)
            .limit(1)
            .execute()
        )
        registros = res.data or []
        if registros:
            reg = registros[0]
            if not bool(reg.get("ativo", True)):
                return False, "Este usuário está inativo. Contate o administrador."
            if verificar_senha(senha_limpa, str(reg.get("senha_hash") or "")):
                return True, {
                    "id": reg.get("id"),
                    "usuario": reg.get("usuario"),
                    "nome_exibicao": str(reg.get("nome_exibicao") or user_limpo).upper(),
                }
            return False, "Usuário ou senha inválidos."
    except Exception:
        # Fallback caso a tabela ainda esteja sendo configurada
        pass

    # Garantia de acesso inicial para admin / SST_admin
    if user_limpo == "admin" and secrets.compare_digest(senha_limpa, "SST_admin"):
        return True, {
            "id": "admin-default",
            "usuario": "admin",
            "nome_exibicao": "ADMINISTRADOR SST",
        }

    return False, "Usuário ou senha inválidos."


def exigir_login() -> bool:
    """
    Exibe a tela de login caso não haja usuário autenticado na sessão.
    Retorna True se autenticado, False se permanece na tela de login.
    """
    if st.session_state.get(CHAVE_SESSAO_USUARIO):
        return True

    st.markdown(
        """
        <style>
            [data-testid="stSidebar"], [data-testid="collapsedControl"] {
                display: none !important;
            }
            .block-container {
                padding-top: 2.5rem !important;
                max-width: 960px !important;
            }
            .sst-login-sub {
                text-align: center;
                font-size: 1.05rem;
                font-weight: 700;
                color: #0b3954;
                letter-spacing: 0.04em;
                margin-top: 0.35rem;
                margin-bottom: 1.25rem;
                text-transform: uppercase;
            }
        </style>
        """,
        unsafe_allow_html=True,
    )

    _, col_centro, _ = st.columns([1, 1.6, 1])

    with col_centro:
        caminho_logo = _encontrar_caminho_logo()
        if caminho_logo:
            st.image(caminho_logo, use_container_width=True)
        else:
            st.markdown(
                "<h1 style='text-align:center; color:#0b3954; margin-bottom:0;'>GLOBEX MULTIMODAL</h1>",
                unsafe_allow_html=True,
            )

        st.markdown(
            '<div class="sst-login-sub">Gestor de Saúde e Segurança do Trabalho</div>',
            unsafe_allow_html=True,
        )

        with st.form("form_login_sst", clear_on_submit=False):
            usuario_input = st.text_input("Usuário", placeholder="Digite seu usuário")
            senha_input = st.text_input("Senha", type="password", placeholder="Digite sua senha")
            entrar = st.form_submit_button("🔐 Entrar no Sistema", type="primary", use_container_width=True)

            if entrar:
                ok, resultado = _autenticar_credenciais(usuario_input, senha_input)
                if ok and isinstance(resultado, dict):
                    st.session_state[CHAVE_SESSAO_USUARIO] = resultado
                    st.rerun()
                else:
                    st.error(str(resultado))

    return False


def encerrar_sessao() -> None:
    st.session_state.pop(CHAVE_SESSAO_USUARIO, None)
    st.rerun()


def _exibir_feedback_auth() -> None:
    info = st.session_state.pop(CHAVE_MSG_AUTH, None)
    if not info:
        return
    if info.get("tipo") == "error":
        st.error(info.get("texto", ""))
    elif info.get("tipo") == "warning":
        st.warning(info.get("texto", ""))
    else:
        st.success(info.get("texto", ""))


def render_gerenciador_usuarios() -> None:
    st.title("🔐 Controle de Usuários e Senhas")
    _exibir_feedback_auth()

    try:
        supabase = get_supabase()
    except Exception as e:
        st.error(f"Erro ao conectar com o Supabase: {e}")
        return

    try:
        res = supabase.table("usuarios_sst").select("id, usuario, nome_exibicao, ativo, created_at").order("usuario").execute()
        usuarios = res.data or []
    except Exception as e:
        st.error(f"Erro ao carregar tabela 'usuarios_sst'. Verifique se o SQL foi executado no Supabase: {e}")
        return

    tab1, tab2, tab3 = st.tabs([
        "👥 Usuários Cadastrados",
        "➕ Cadastrar Novo Usuário",
        "✏️ Alterar Senha / Gerenciar Acesso",
    ])

    with tab1:
        st.subheader("Usuários com Acesso ao Sistema")
        if usuarios:
            linhas = [
                {
                    "Usuário (Login)": str(u.get("usuario") or "").lower(),
                    "Nome de Exibição": str(u.get("nome_exibicao") or "").upper(),
                    "Status": "ATIVO" if bool(u.get("ativo", True)) else "INATIVO",
                }
                for u in usuarios
            ]
            st.dataframe(pd.DataFrame(linhas), use_container_width=True, hide_index=True)
        else:
            st.info("Nenhum usuário cadastrado na tabela 'usuarios_sst'.")

    with tab2:
        st.subheader("Novo Usuário")
        with st.form("form_novo_usuario_sst", clear_on_submit=True):
            c1, c2 = st.columns(2)
            with c1:
                novo_usuario = st.text_input("Login (usuário) *", placeholder="ex: maria.silva")
            with c2:
                novo_nome = st.text_input("Nome de Exibição *", placeholder="EX: MARIA SILVA")

            c3, c4 = st.columns(2)
            with c3:
                nova_senha = st.text_input("Senha *", type="password")
            with c4:
                confirma_senha = st.text_input("Confirmar Senha *", type="password")

            if st.form_submit_button("💾 Criar Usuário", type="primary"):
                login_l = str(novo_usuario or "").strip().lower()
                nome_l = str(novo_nome or "").strip().upper()
                if not login_l or not nome_l or not nova_senha:
                    st.warning("Preencha todos os campos obrigatórios.")
                elif " " in login_l:
                    st.warning("O login não deve conter espaços (use ponto ou underline, ex: maria.silva).")
                elif nova_senha != confirma_senha:
                    st.warning("A senha e a confirmação não conferem.")
                elif len(nova_senha) < 4:
                    st.warning("A senha deve ter pelo menos 4 caracteres.")
                else:
                    try:
                        payload = {
                            "usuario": login_l,
                            "nome_exibicao": nome_l,
                            "senha_hash": gerar_hash_senha(nova_senha),
                            "ativo": True,
                        }
                        supabase.table("usuarios_sst").insert(payload).execute()
                        st.session_state[CHAVE_MSG_AUTH] = {
                            "tipo": "success",
                            "texto": f"Usuário '{login_l}' cadastrado com sucesso!",
                        }
                        st.rerun()
                    except Exception as err:
                        st.error(f"Erro ao cadastrar usuário (verifique se o login já existe): {err}")

    with tab3:
        st.subheader("Redefinir Senha ou Status")
        if not usuarios:
            st.info("Nenhum usuário disponível para edição.")
        else:
            mapa_u = {str(u["id"]): u for u in usuarios if u.get("id")}
            sel_id = st.selectbox(
                "Selecione o Usuário",
                options=list(mapa_u.keys()),
                format_func=lambda k: f"{mapa_u[k]['usuario']} — {mapa_u[k]['nome_exibicao']}",
            )
            u_atual = mapa_u[sel_id]
            eh_admin_principal = str(u_atual.get("usuario") or "").lower() == "admin"

            with st.form(f"form_editar_usuario_{sel_id}"):
                ed_nome = st.text_input(
                    "Nome de Exibição",
                    value=str(u_atual.get("nome_exibicao") or "").upper(),
                )
                ed_nova_senha = st.text_input(
                    "Nova Senha (deixe em branco para manter a atual)",
                    type="password",
                )
                ed_ativo = st.checkbox(
                    "Usuário ativo",
                    value=bool(u_atual.get("ativo", True)),
                    disabled=eh_admin_principal,
                )

                col_s, col_e = st.columns(2)
                btn_salvar = col_s.form_submit_button("💾 Salvar Alterações", type="primary", use_container_width=True)
                btn_excluir = col_e.form_submit_button(
                    "🗑️ Excluir Usuário",
                    disabled=eh_admin_principal,
                    use_container_width=True,
                )

            if btn_salvar:
                if not ed_nome.strip():
                    st.warning("Informe o nome de exibição.")
                else:
                    try:
                        upd: dict = {
                            "nome_exibicao": ed_nome.strip().upper(),
                            "ativo": True if eh_admin_principal else bool(ed_ativo),
                        }
                        if ed_nova_senha:
                            if len(ed_nova_senha) < 4:
                                st.warning("A nova senha deve ter pelo menos 4 caracteres.")
                                st.stop()
                            upd["senha_hash"] = gerar_hash_senha(ed_nova_senha)

                        supabase.table("usuarios_sst").update(upd).eq("id", sel_id).execute()
                        st.session_state[CHAVE_MSG_AUTH] = {
                            "tipo": "success",
                            "texto": f"Dados do usuário '{u_atual['usuario']}' atualizados com sucesso!",
                        }
                        st.rerun()
                    except Exception as err:
                        st.error(f"Erro ao atualizar usuário: {err}")

            if btn_excluir and not eh_admin_principal:
                try:
                    supabase.table("usuarios_sst").delete().eq("id", sel_id).execute()
                    st.session_state[CHAVE_MSG_AUTH] = {
                        "tipo": "success",
                        "texto": f"Usuário '{u_atual['usuario']}' excluído com sucesso!",
                    }
                    st.rerun()
                except Exception as err:
                    st.error(f"Erro ao excluir usuário: {err}")
