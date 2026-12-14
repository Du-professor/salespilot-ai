import assert from 'node:assert/strict';
import http from 'node:http';
import { mkdtemp, readFile, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import { isSkillName } from '@deepseek-ai/dsh-skill';
import * as plugin from '../lib/index.js';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const pkgRoot = path.resolve(__dirname, '..');

function createMockContext() {
  const registeredTools = new Map();
  const registeredProviders = [];
  const ctx = {
    tools: {
      register(def) {
        registeredTools.set(def.name, def);
        return () => registeredTools.delete(def.name);
      },
    },
    skills: {
      registerProvider(factory) {
        const controller = new AbortController();
        const provider = factory({
          signal: controller.signal,
          invalidate() {},
        });
        registeredProviders.push(provider);
        return () => controller.abort();
      },
    },
    inject(deps, cb) {
      if (Array.isArray(deps) && deps.includes('skills')) {
        cb(ctx);
      }
      return () => {};
    },
  };
  return { ctx, registeredTools, registeredProviders };
}

test('manifest, assets, cordis.patch.yml, and locales satisfy dsh-plugin contract', async () => {
  const pkg = JSON.parse(await readFile(path.join(pkgRoot, 'package.json'), 'utf8'));
  assert.equal(pkg.name, 'dsh-plugin-salespilot');
  assert.equal(pkg.private, false);
  assert.equal(pkg.license, 'MIT');
  assert.equal(pkg.type, 'module');
  assert.equal(pkg.dsh?.manifestVersion, 1);
  assert.equal(pkg.dsh?.bundle?.patch, './cordis.patch.yml');

  const patch = await readFile(path.join(pkgRoot, 'cordis.patch.yml'), 'utf8');
  assert.match(patch, /id:\s*salespilot/);
  assert.match(patch, /name:\s*dsh-plugin-salespilot/);

  const icon = await readFile(path.join(pkgRoot, 'assets/icon-180.png'));
  assert.equal(icon.subarray(0, 8).toString('hex'), '89504e470d0a1a0a');
  assert.ok(icon.length < 32 * 1024, `icon size ${icon.length} exceeds 32 KiB`);

  const en = JSON.parse(await readFile(path.join(pkgRoot, 'locale/en.json'), 'utf8'));
  const zh = JSON.parse(await readFile(path.join(pkgRoot, 'locale/zh.json'), 'utf8'));
  assert.ok(en.meta?.title && en.meta?.description);
  assert.ok(zh.meta?.title && zh.meta?.description);
});

test('plugin registers 4 tools and 5 valid skills and bridges HTTP endpoints', async () => {
  const requests = [];
  const server = http.createServer(async (req, res) => {
    const chunks = [];
    for await (const chunk of req) chunks.push(chunk);
    const rawBody = Buffer.concat(chunks);
    requests.push({
      method: req.method,
      url: req.url,
      auth: req.headers.authorization,
      contentType: req.headers['content-type'] || '',
      bodyText: rawBody.toString('utf8'),
    });

    if (req.url === '/api/v1/library/knowledge-bases' && req.method === 'GET') {
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(
        JSON.stringify([
          {
            knowledge_base_id: 'kb-ipc',
            name: 'Industrial Box PC',
            description: 'Embedded controller datasheets',
            index_state: 'available',
            access_policy: 'org_published',
            active_index_version: 'idx-v3',
            embedding_model_id: 'bge-m3',
            text_model_name: 'DeepSeek V3',
            vision_model_name: null,
          },
        ]),
      );
      return;
    }

    if (req.url === '/api/v1/recommendations/attachments' && req.method === 'POST') {
      res.writeHead(201, { 'Content-Type': 'application/json' });
      res.end(
        JSON.stringify({
          attachment_id: 'att-mock-1',
          filename: 'rfq.txt',
          kind: 'document',
          status: 'ready',
          media_type: 'text/plain',
          size_bytes: 24,
          error_message: null,
        }),
      );
      return;
    }

    if (req.url === '/api/v1/recommendations/turns' && req.method === 'POST') {
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(
        JSON.stringify({
          turn_id: 'turn-mock-9',
          conversation_id: 'dsh-conv-mock',
          created_at: '2026-12-14T00:00:00Z',
          status: 'recommended',
          answer: 'Recommend SP-IPC-700 for fanless -20~60C industrial vision deployment.',
          models: ['SP-IPC-700'],
          citations: [
            {
              document_id: 'doc-ipc-1',
              version: 'v1',
              filename: 'SP-IPC-700-Manual.pdf',
              knowledge_base_id: 'kb-ipc',
              knowledge_base_name: 'Industrial Box PC',
              page: 12,
              section: 'Thermal Envelope',
              excerpt: 'Wide temperature operation from -20C to 60C fanless.',
            },
          ],
          manuals: [
            {
              document_id: 'doc-ipc-1',
              version: 'v1',
              filename: 'SP-IPC-700-Manual.pdf',
            },
          ],
          has_report: true,
          knowledge_base_ids: ['kb-ipc'],
          attachments: [],
          invoked_skill: {
            slug: 'compare',
            command: '/compare',
            name_zh: '多型号参数对比表',
            name_en: 'Multi-Model Spec Comparison',
            version: 1,
          },
        }),
      );
      return;
    }

    if (req.url === '/api/v1/recommendations/retrieve' && req.method === 'POST') {
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(
        JSON.stringify({
          status: 'retrieved',
          message: 'Matched 1 chunk',
          total: 1,
          hits: [
            {
              chunk_id: 'chk-1',
              document_id: 'doc-ipc-1',
              version: 'v1',
              filename: 'SP-IPC-700-Manual.pdf',
              knowledge_base_id: 'kb-ipc',
              page: 12,
              section: 'Thermal Envelope',
              score: 0.94,
              text: 'Supports -20C to 60C wide temp fanless enclosure.',
            },
          ],
        }),
      );
      return;
    }

    if (req.url === '/api/v1/recommendations/history/turn-mock-9/report.md' && req.method === 'GET') {
      res.writeHead(200, { 'Content-Type': 'text/markdown; charset=utf-8' });
      res.end('# Selection Report\n\n- SP-IPC-700\n');
      return;
    }

    res.writeHead(404);
    res.end();
  });

  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  const address = server.address();
  const baseUrl = `http://127.0.0.1:${address.port}`;
  const workDir = await mkdtemp(path.join(tmpdir(), 'dsh-salespilot-'));
  const sampleFile = path.join(workDir, 'rfq.txt');
  await writeFile(sampleFile, 'Need -20C wide temp box PC', 'utf8');

  try {
    const mockToken = ['sp', 'pat', 'mock', '001'].join('_');
    const cfg = plugin.Config({
      endpointUrl: baseUrl,
      apiToken: mockToken,
      defaultKnowledgeBaseIds: ['kb-ipc'],
      defaultLocale: 'en-US',
    });
    assert.equal(cfg.timeoutMs, 60000);
    assert.equal(cfg.registerBundledSkills, true);

    const { ctx, registeredTools, registeredProviders } = createMockContext();
    plugin.apply(ctx, cfg);

    assert.deepEqual(
      [...registeredTools.keys()].sort(),
      ['salespilot_ask', 'salespilot_get_report', 'salespilot_list_kbs', 'salespilot_retrieve_specs'],
    );
    assert.equal(registeredProviders.length, 1);

    const execCtx = { signal: new AbortController().signal };

    // 1. list_kbs
    const listRes = await registeredTools.get('salespilot_list_kbs').execute({}, execCtx);
    assert.equal(listRes.knowledgeBases.length, 1);
    assert.equal(listRes.knowledgeBases[0].id, 'kb-ipc');
    const listBlocks = registeredTools.get('salespilot_list_kbs').output.render({}, listRes);
    assert.match(listBlocks[0].text, /Industrial Box PC/);

    // 2. ask with local attachment & skill
    const askRes = await registeredTools.get('salespilot_ask').execute(
      {
        query: 'Recommend fanless wide-temp IPC',
        skill: 'compare',
        attachmentPaths: [sampleFile],
      },
      execCtx,
    );
    assert.equal(askRes.turnId, 'turn-mock-9');
    assert.equal(askRes.invokedSkill, 'compare');
    assert.equal(askRes.citations[0].page, 12);
    const askBlocks = registeredTools.get('salespilot_ask').output.render({ query: 'x' }, askRes);
    assert.match(askBlocks[0].text, /SP-IPC-700/);
    assert.match(askBlocks[0].text, /p\.12/);

    // Verify Bearer token and multipart + turn payloads
    const attReq = requests.find((r) => r.url === '/api/v1/recommendations/attachments');
    assert.equal(attReq.auth, `Bearer ${mockToken}`);
    assert.match(attReq.contentType, /multipart\/form-data/);

    const turnReq = JSON.parse(requests.find((r) => r.url === '/api/v1/recommendations/turns').bodyText);
    assert.deepEqual(turnReq.attachment_ids, ['att-mock-1']);
    assert.deepEqual(turnReq.knowledge_base_ids, ['kb-ipc']);
    assert.match(turnReq.text, /^\/compare /);

    // 3. retrieve_specs
    const retRes = await registeredTools
      .get('salespilot_retrieve_specs')
      .execute({ query: '-20C thermal', topK: 4 }, execCtx);
    assert.equal(retRes.hits.length, 1);
    assert.equal(retRes.hits[0].page, 12);

    // 4. get_report
    const repRes = await registeredTools.get('salespilot_get_report').execute({ turnId: 'turn-mock-9' }, execCtx);
    assert.match(repRes.markdown, /# Selection Report/);

    // 5. AbortSignal propagation
    const abortedController = new AbortController();
    abortedController.abort(new DOMException('Caller cancelled', 'AbortError'));
    await assert.rejects(
      registeredTools.get('salespilot_list_kbs').execute({}, { signal: abortedController.signal }),
      (err) => err?.name === 'AbortError',
    );

    // 6. Bundled skills provider
    const provider = registeredProviders[0];
    const candidates = await provider.list({});
    assert.equal(candidates.length, 5);
    for (const c of candidates) {
      assert.ok(isSkillName(c.name), `invalid kebab-case skill name: ${c.name}`);
      const loaded = await provider.get(c, {});
      assert.ok(loaded && loaded.content.includes(`name: ${c.name}`));
    }
  } finally {
    await rm(workDir, { recursive: true, force: true });
    await new Promise((resolve) => server.close(resolve));
  }
});
