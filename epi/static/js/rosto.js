// Reconhecimento facial 100% no navegador via face-api.js (biblioteca
// vendorizada em static/js/vendor/, modelos em static/models/) — sem
// servidor, sem hardware especial, sem ponte local nenhuma. Diferente da
// digital (que precisou de SDK/driver), aqui qualquer câmera (webcam do PC
// ou câmera do celular) já funciona.
const ROSTO_MODELOS_URL = "/static/models";
// Distância euclidiana entre dois descritores — convenção da própria
// face-api.js: abaixo de 0.6 é considerado a mesma pessoa. Ponto de partida
// razoável (ao contrário do leitor de digital, aqui é um valor documentado
// pela biblioteca, não um chute) — vale recalibrar com uso real se der
// muito falso positivo/negativo.
const ROSTO_LIMIAR_DISTANCIA = 0.6;

let _modelosCarregados = null;

function carregarModelosRosto() {
  if (!_modelosCarregados) {
    _modelosCarregados = Promise.all([
      faceapi.nets.tinyFaceDetector.loadFromUri(ROSTO_MODELOS_URL),
      faceapi.nets.faceLandmark68Net.loadFromUri(ROSTO_MODELOS_URL),
      faceapi.nets.faceRecognitionNet.loadFromUri(ROSTO_MODELOS_URL),
    ]);
  }
  return _modelosCarregados;
}

// Extrai o descritor (array de 128 números) e a caixa delimitadora do rosto
// (em pixels da própria imagem) de uma imagem/vídeo/canvas. Retorna null se
// nenhum rosto foi encontrado. inputSize maior que o padrão (416 -> 512)
// deixa a detecção mais tolerante com foto fora de enquadramento ideal —
// o custo extra não pesa aqui porque roda uma vez por foto, não em vídeo.
async function extrairDescritorRosto(elemento) {
  await carregarModelosRosto();
  const deteccao = await faceapi
    .detectSingleFace(elemento, new faceapi.TinyFaceDetectorOptions({ inputSize: 512 }))
    .withFaceLandmarks()
    .withFaceDescriptor();
  if (!deteccao) return null;
  const caixa = deteccao.detection.box;
  return {
    descritor: Array.from(deteccao.descriptor),
    caixa: { x: caixa.x, y: caixa.y, width: caixa.width, height: caixa.height },
  };
}

function distanciaRosto(descritorA, descritorB) {
  return faceapi.euclideanDistance(descritorA, descritorB);
}

// --- Câmera (getUserMedia) ---
// Exige contexto seguro (HTTPS ou localhost) — o navegador recusa acesso à
// câmera em http:// puro fora de localhost (ex.: acessando por IP da rede
// local sem HTTPS). Nesse caso, só o "escolher arquivo" funciona.
async function iniciarCameraRosto(elementoVideo, modoCamera) {
  const stream = await navigator.mediaDevices.getUserMedia({
    video: { facingMode: modoCamera || "user" },
    audio: false,
  });
  elementoVideo.srcObject = stream;
  await elementoVideo.play();
  return stream;
}

function pararCameraRosto(stream) {
  if (stream) stream.getTracks().forEach((faixa) => faixa.stop());
}

// Troca câmera frontal <-> traseira: para o stream atual e liga de novo no
// modo oposto. celular sem câmera traseira acessível (ou PC com 1 webcam só)
// pode falhar aqui — nesse caso mantém a câmera antiga ligada, não trava nada.
async function alternarCameraRosto(elementoVideo, streamAtual, modoAtual) {
  const novoModo = modoAtual === "environment" ? "user" : "environment";
  const novoStream = await iniciarCameraRosto(elementoVideo, novoModo);
  pararCameraRosto(streamAtual);
  return { stream: novoStream, modo: novoModo };
}

function capturarFotoDaCamera(elementoVideo) {
  const canvas = document.createElement("canvas");
  canvas.width = elementoVideo.videoWidth;
  canvas.height = elementoVideo.videoHeight;
  canvas.getContext("2d").drawImage(elementoVideo, 0, 0);
  return canvas;
}

// --- Arquivo escolhido (upload ou "tirar foto" nativo do celular via
// <input type=file accept=image/* capture>, que não exige HTTPS) ---
function carregarImagemDeArquivo(arquivo) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = reject;
    img.src = URL.createObjectURL(arquivo);
  });
}

// --- Identificação contínua (Lançamento) — mesmo espírito de
// identificarContinuamente em biometria.js: fica tentando em loop, com
// pausa entre tentativas, silenciosa quando nenhum rosto é encontrado no
// frame (caso normal enquanto ninguém está na frente da câmera). ---
const ROSTO_PAUSA_APOS_LEITURA_MS = 1500;
const ROSTO_PAUSA_SEM_ROSTO_MS = 500;

function identificarRostoContinuamente(elementoVideo, obterCandidatos, { onIdentificado, onSemMatch, onErro }) {
  let ativo = true;

  async function loop() {
    try {
      await carregarModelosRosto();
    } catch (erro) {
      onErro("Não foi possível carregar os modelos de reconhecimento facial.");
      return;
    }

    while (ativo) {
      try {
        const resultado = await extrairDescritorRosto(elementoVideo);
        if (!ativo) return;

        if (!resultado) {
          await new Promise((r) => setTimeout(r, ROSTO_PAUSA_SEM_ROSTO_MS));
          continue;
        }

        const candidatos = obterCandidatos();
        let melhorId = null;
        let melhorDistancia = Infinity;
        let algumCandidatoValido = false;
        for (const candidato of candidatos) {
          // Descritor salvo com tamanho diferente do que o modelo atual
          // produz (registro antigo, de alguma versão anterior do código,
          // ou corrompido) não pode ser comparado — pular em vez de deixar
          // o euclideanDistance da face-api estourar e travar a tela inteira
          // num loop de erro infinito.
          if (!Array.isArray(candidato.descritor) || candidato.descritor.length !== resultado.descritor.length) {
            console.warn("Descritor de rosto com tamanho incompatível, ignorando candidato:", candidato.funcionario_id,
              "esperado", resultado.descritor.length, "recebido", candidato.descritor && candidato.descritor.length);
            continue;
          }
          algumCandidatoValido = true;
          const d = distanciaRosto(resultado.descritor, candidato.descritor);
          if (d < melhorDistancia) {
            melhorDistancia = d;
            melhorId = candidato.funcionario_id;
          }
        }

        if (!algumCandidatoValido) {
          onErro("Rosto cadastrado num formato antigo/incompatível. Recadastre o rosto dessa pessoa.");
        } else if (melhorDistancia <= ROSTO_LIMIAR_DISTANCIA) {
          onIdentificado({ funcionario_id: melhorId, distancia: melhorDistancia });
        } else {
          onSemMatch(melhorDistancia);
        }
        await new Promise((r) => setTimeout(r, ROSTO_PAUSA_APOS_LEITURA_MS));
      } catch (erro) {
        if (!ativo) return;
        onErro(erro.message || String(erro));
        await new Promise((r) => setTimeout(r, 3000));
      }
    }
  }

  loop();
  return { parar: () => { ativo = false; } };
}
