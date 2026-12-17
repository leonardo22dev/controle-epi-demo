// Tema claro/escuro: o valor inicial já é aplicado antes do <body> renderizar
// via script inline no <head> de base.html (evita "flash" de tema errado).
// Aqui só o clique do botão e o rótulo correto no carregamento da página.
function alternarTema() {
  const atual = document.documentElement.getAttribute("data-theme") || "dark";
  const novo = atual === "dark" ? "light" : "dark";
  document.documentElement.setAttribute("data-theme", novo);
  localStorage.setItem("epi-tema", novo);
  atualizarRotuloTema();
}

function atualizarRotuloTema() {
  const botao = document.getElementById("botao-tema");
  if (!botao) return;
  const atual = document.documentElement.getAttribute("data-theme") || "dark";
  botao.textContent = atual === "dark" ? "Modo claro" : "Modo escuro";
}

// Sidebar no mobile (abre/fecha como painel sobreposto)
function abrirMenuMobile() {
  document.body.classList.add("sidebar-aberta");
}
function fecharMenuMobile() {
  document.body.classList.remove("sidebar-aberta");
}

document.addEventListener("DOMContentLoaded", atualizarRotuloTema);

// Confirmação antes de excluir (usado nos botões/forms de exclusão em todos os módulos)
document.addEventListener("submit", function (evento) {
  const form = evento.target;
  if (form.matches("[data-confirmar]")) {
    const mensagem = form.getAttribute("data-confirmar") || "Confirma esta ação?";
    if (!window.confirm(mensagem)) {
      evento.preventDefault();
    }
  }
});

// PWA: registra o Service Worker (cache dos arquivos estáticos + tela de
// "sem conexão"). Só funciona em HTTPS (ou localhost) — em produção isso
// significa "atrás do Cloudflare Tunnel", nunca em http:// puro.
if ("serviceWorker" in navigator) {
  window.addEventListener("load", function () {
    navigator.serviceWorker.register("/sw.js").catch(function () {
      // Sem HTTPS (ex.: acesso local via http://) ou navegador sem suporte —
      // o app continua funcionando normal, só sem os recursos de PWA.
    });
  });
}
