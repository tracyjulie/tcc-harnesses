import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const raiz = path.dirname(fileURLToPath(import.meta.url));
const obrigatorios = ['index.html', 'estilos.css', 'app.js'];

for (const arquivo of obrigatorios) {
  const caminho = path.join(raiz, arquivo);
  if (!fs.existsSync(caminho) || fs.statSync(caminho).size === 0) {
    console.error(`build: arquivo ausente ou vazio: ${arquivo}`);
    process.exit(1);
  }
}

console.log('build: site estatico integro');
