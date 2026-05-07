// @vitest-environment node

import { execFileSync } from 'node:child_process';
import { mkdtempSync, readFileSync, readdirSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';

import { describe, expect, it } from 'vitest';

const buildDir = mkdtempSync(
  path.join(os.tmpdir(), 'frontend-mock-dossiers-bundle-'),
);

execFileSync(
  process.execPath,
  [path.resolve(process.cwd(), 'node_modules', 'vite', 'bin', 'vite.js'), 'build', '--outDir', buildDir, '--emptyOutDir'],
  {
    cwd: process.cwd(),
    stdio: 'pipe',
    encoding: 'utf8',
  },
);

function readAssetsDir(): string[] {
  return readdirSync(path.join(buildDir, 'assets'));
}

function readIndexBundles(): string {
  const assetsDir = path.join(buildDir, 'assets');
  const indexFiles = readAssetsDir().filter((file) => /^index-.*\.js$/.test(file));

  return indexFiles
    .map((file) => readFileSync(path.join(assetsDir, file), 'utf8'))
    .join('\n');
}

describe('mock dossiers bundle regression', () => {
  it('emits a separate chunk for the mock dossiers fixture', () => {
    expect(readAssetsDir()).toEqual(
      expect.arrayContaining([
        expect.stringMatching(/^mock-dossiers-data-.*\.js$/),
      ]),
    );
  });

  it('keeps the fixture text out of the main index bundle', () => {
    const indexBundle = readIndexBundles();

    expect(indexBundle).not.toContain('Acme Ltda');
  });
});