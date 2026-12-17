// Campo de assinatura por toque/mouse — usa Pointer Events (unifica touch e
// mouse num só conjunto de eventos, funciona igual em celular e desktop).
// Sem biblioteca nenhuma: só desenhar linha entre pontos consecutivos.
(function () {
  var canvas = document.getElementById("canvas-assinatura");
  if (!canvas) return;

  var ctx = canvas.getContext("2d");
  var desenhando = false;
  var temTraco = false;
  var ultimoX, ultimoY;

  function configurarTraco() {
    ctx.lineWidth = 2.5;
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    ctx.strokeStyle = "#000000";
  }

  // Redimensiona o canvas pro tamanho real que ele ocupa na tela (CSS),
  // escalando pelo devicePixelRatio pra não ficar borrado em tela de
  // celular — só roda uma vez no carregamento; girar a tela depois do
  // usuário já ter começado a assinar apagaria o traço, então não
  // re-redimensiona em resize (troca-off simples, não vale a complexidade).
  function redimensionar() {
    var dpr = window.devicePixelRatio || 1;
    var rect = canvas.getBoundingClientRect();
    canvas.width = rect.width * dpr;
    canvas.height = rect.height * dpr;
    ctx.scale(dpr, dpr);
    configurarTraco();
  }

  function posicao(evento) {
    var rect = canvas.getBoundingClientRect();
    return { x: evento.clientX - rect.left, y: evento.clientY - rect.top };
  }

  canvas.style.touchAction = "none";

  canvas.addEventListener("pointerdown", function (evento) {
    desenhando = true;
    temTraco = true;
    var p = posicao(evento);
    ultimoX = p.x;
    ultimoY = p.y;
    canvas.setPointerCapture(evento.pointerId);
  });

  canvas.addEventListener("pointermove", function (evento) {
    if (!desenhando) return;
    var p = posicao(evento);
    ctx.beginPath();
    ctx.moveTo(ultimoX, ultimoY);
    ctx.lineTo(p.x, p.y);
    ctx.stroke();
    ultimoX = p.x;
    ultimoY = p.y;
  });

  function pararDesenho() {
    desenhando = false;
  }
  canvas.addEventListener("pointerup", pararDesenho);
  canvas.addEventListener("pointerleave", pararDesenho);
  canvas.addEventListener("pointercancel", pararDesenho);

  redimensionar();

  var botaoLimpar = document.getElementById("botao-limpar-assinatura");
  if (botaoLimpar) {
    botaoLimpar.addEventListener("click", function () {
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      temTraco = false;
    });
  }

  var form = document.getElementById("form-assinatura");
  var campoImagem = document.getElementById("campo-imagem-assinatura");
  if (form && campoImagem) {
    form.addEventListener("submit", function (evento) {
      if (!temTraco) {
        evento.preventDefault();
        alert("Assine no campo acima antes de confirmar.");
        return;
      }
      campoImagem.value = canvas.toDataURL("image/png");
    });
  }
})();
