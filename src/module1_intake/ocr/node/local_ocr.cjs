/* Image-driven local OCR. It never reads a medication list or ground truth.
 *
 * One-shot:  node local_ocr.cjs <image> <output.json> [options.json]
 * Serve:     node local_ocr.cjs --serve [workers]
 *   Keeps Tesseract workers loaded for a whole request. Reads one JSON job per
 *   stdin line {"id", "image", "output", "options"} and answers one line
 *   {"id", "ok", "error"} on stdout after writing the same output file as the
 *   one-shot mode. Prints {"ready": true} once the workers are loaded.
 */
const fs = require('node:fs');
const path = require('node:path');
const readline = require('node:readline');
const {createWorker} = require('./ocr/node_modules/tesseract.js');

function weights(directory) {
  let result = [];
  for (const entry of fs.readdirSync(directory, {withFileTypes: true})) {
    const target = path.join(directory, entry.name);
    if (entry.isDirectory()) result.push(...weights(target));
    else if (entry.name.endsWith('.traineddata.gz')) result.push(target);
  }
  return result;
}

function prepareModels() {
  const langPath = path.join(__dirname, 'ocr', 'tessdata');
  fs.mkdirSync(langPath, {recursive: true});
  for (const lang of ['vie', 'eng']) {
    const modelRoot = path.join(__dirname, 'ocr', 'node_modules', '@tesseract.js-data', lang);
    const files = weights(modelRoot);
    const source = files.find(item => item.includes('best_int')) || files[0];
    if (!source) throw new Error(`Local OCR weights missing for ${lang}`);
    const target = path.join(langPath, `${lang}.traineddata.gz`);
    if (!fs.existsSync(target)) fs.copyFileSync(source, target);
  }
  return langPath;
}

function startWorker(langPath) {
  return createWorker('vie+eng', 1, {
    langPath,
    cachePath: langPath,
    workerPath: require.resolve('./ocr/node_modules/tesseract.js/src/worker-script/node/index.js'),
    corePath: path.join(__dirname, 'ocr', 'node_modules', 'tesseract.js-core')
  });
}

async function recognizeTo(worker, input, output, options, started) {
  // Set every parameter on every job: a reused worker must not keep a previous PSM.
  await worker.setParameters({preserve_interword_spaces: '1', tessedit_pageseg_mode: String(options.psm ?? 3)});
  const result = await worker.recognize(input, options.rectangle ? {rectangle: options.rectangle} : {}, {text: true, blocks: true, tsv: true});
  const words = [];
  for (const block of result.data.blocks || [])
    for (const paragraph of block.paragraphs || [])
      for (const line of paragraph.lines || [])
        for (const word of line.words || [])
          words.push({text: word.text, confidence: word.confidence, bbox: word.bbox});

  fs.writeFileSync(output, JSON.stringify({
    provider: 'Tesseract.js',
    version: '6.0.1',
    model: 'Tesseract LSTM',
    languages: ['vie', 'eng'],
    recognition_options: options,
    text: result.data.text,
    confidence: result.data.confidence,
    words,
    tsv: result.data.tsv,
    duration_seconds: (Date.now() - started) / 1000
  }, null, 2));
}

async function oneShot() {
  const started = Date.now();
  const input = path.resolve(process.argv[2]);
  const output = path.resolve(process.argv[3]);
  // Optional local experiment settings; the API keeps its existing defaults.
  const options = process.argv[4] ? JSON.parse(fs.readFileSync(process.argv[4], 'utf8')) : {};
  const worker = await startWorker(prepareModels());
  try {
    await recognizeTo(worker, input, output, options, started);
  } finally {
    await worker.terminate();
  }
}

async function serve(count) {
  const langPath = prepareModels();
  const idle = await Promise.all(Array.from({length: count}, () => startWorker(langPath)));
  const all = [...idle];
  const queue = [];
  const reply = message => process.stdout.write(JSON.stringify(message) + '\n');

  function dispatch() {
    while (idle.length && queue.length) {
      const worker = idle.pop();
      const job = queue.shift();
      recognizeTo(worker, path.resolve(job.image), path.resolve(job.output), job.options || {}, Date.now())
        .then(() => reply({id: job.id, ok: true}))
        .catch(error => reply({id: job.id, ok: false, error: error.message}))
        .finally(() => { idle.push(worker); dispatch(); });
    }
  }

  const lines = readline.createInterface({input: process.stdin});
  lines.on('line', line => {
    if (!line.trim()) return;
    try {
      queue.push(JSON.parse(line));
    } catch (error) {
      reply({id: null, ok: false, error: 'invalid job'});
      return;
    }
    dispatch();
  });
  // The caller closes stdin when the request ends; finish running jobs, then exit.
  lines.on('close', async () => {
    while (queue.length || idle.length < all.length) await new Promise(resolve => setTimeout(resolve, 20));
    await Promise.all(all.map(worker => worker.terminate()));
    process.exit(0);
  });
  reply({ready: true});
}

const main = process.argv[2] === '--serve'
  ? serve(Math.max(1, Math.min(4, Number(process.argv[3]) || 2)))
  : oneShot();
main.catch(error => {
  console.error(`Local OCR failed: ${error.message}`);
  process.exitCode = 1;
});
