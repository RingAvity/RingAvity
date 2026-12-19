import {LookupCase} from './ScientificViews'
import {DocumentButtons} from './Files'
import { useEffect, useState } from 'react'
import { X, ArrowUpRight, RotateCcw, Minus, Plus } from 'lucide-react'
import Markdown from 'react-markdown'
import { cases, initialView, type View } from './Trace'
import { brief, commands } from './skills'
import {
  desktop,
  exportText,
  nodeTask,
  type NodeState,
  type Skill,
  type Doc,
  type Model,
  type Proof,
} from './common'
import { CopyInstruction, nodeInstruction, nodeScript } from './Setup'
import { useText } from '../i18n'

export type Pair = { url: string; key: string }
export function Nodes({ pair, save }: { pair: Pair; save: (pair: Pair) => void }) {
  const t = useText(),
    [form, edit] = useState(pair),
    [state, set] = useState<NodeState>(),
    [error, fail] = useState(''),
    [pending, wait] = useState(false)
  const [remote, selectRemote] = useState(false)
  const instruction = nodeInstruction(t,remote)
  async function act(a: string) {
    wait(true)
    fail('')
    try {
      const result = await nodeTask(form.url, form.key, a)
      set(result)
      save(form)
    } catch (e) {
      fail(/401/.test(String(e)) ? t('配对码不正确，请从当前运行的终端重新复制。','Copy the current pairing key from the running terminal and try again.')
        : /fetch|network|timeout/i.test(String(e)) ? (remote ? t('未连接。请确认服务器连接器和本机 SSH 窗口都还开着。','Check that both the server connector and the local SSH session are running.') : t('未连接。请确认连接器正在运行，并允许浏览器访问本机。','Check that the connector is running and allow your browser to access this computer.'))
        : String(e))
      set(undefined)
    } finally {
      wait(false)
    }
  }
  useEffect(() => {
    if (pair.key) void act('status')
  }, [])
  useEffect(() => {
    if (state?.job?.status !== 'running') return
    const timer = setTimeout(() => void act('status'), 1400)
    return () => clearTimeout(timer)
  }, [state])
  const job = state?.job,
    output = job?.result
  return (
    <>
      <h2>{t('计算节点', 'Compute node')}</h2>
      {!state ? (
        <div className="node-setup">
          <p>{t('选择哪台电脑负责计算。连接后，可以在工作台查看它的资源和运行状态。','Choose where to run your work. Once connected, you can check resources and status here.')}</p>
          <div className="node-target" role="group" aria-label={t('计算位置','Run on')}>
            {[t('这台电脑','This computer'),t('远程服务器','Remote server')].map((label,i)=>
              <button type="button" key={label} aria-pressed={remote===(i===1)}
                onClick={()=>{if(remote!==Boolean(i)){selectRemote(Boolean(i));edit({url:'http://127.0.0.1:8792',key:''});fail('')}}}
                disabled={pending}>{label}</button>)}
          </div>
          <section className="node-start">
            <h3>{t('1. 启动连接器','1. Start the connector')}</h3>
            <p>{t('把下面这句话发给本机的 Codex、Cursor 或 Claude Code。','Paste this into Codex, Cursor or Claude Code on this computer.')}</p>
            <CopyInstruction key={instruction} text={instruction}/>
            <details key={String(remote)}>
              <summary>{t('我想自己安装','Set up manually')}</summary>
              <ol>
                <li><a href={nodeScript} download="ringavity_node.py" className="textlink">{t('下载连接器','Download connector')}<ArrowUpRight/></a>
                  {remote?t('，将文件放到服务器上。',' and copy the file to your server.'):t('，在下载目录打开终端。',' and open a terminal in your downloads folder.')}</li>
                <li>{remote?t('登录服务器，在文件所在目录运行：','Sign in to the server and run this in the file directory:'):t('运行下面的命令，保持终端打开。','Run this command and leave the terminal open.')}
                  <pre>{!remote && /Windows/.test(navigator.userAgent)?'py -3':'python3'} ringavity_node.py{!desktop && location.hostname!=='ringavity.org'?' --origin '+location.origin:''}</pre>
                </li>
                {remote && <li>{t('保留服务器终端，在这台电脑另开终端。把 user@host 换成你的 SSH 登录地址，再运行：','Leave that session open. In a new local terminal replace user@host with your SSH login and run:')}
                  <pre>ssh -N -L 127.0.0.1:8792:127.0.0.1:8792 user@host</pre></li>}
              </ol>
            </details>
          </section>
          <form onSubmit={e=>{e.preventDefault();void act('status')}}>
            <h3>{t('2. 输入配对码','2. Enter the pairing key')}</h3>
            <p id="key-help">{remote?t('复制服务器终端中 Pairing key: 后面的一串字符，粘贴到这里。','Paste the characters after Pairing key: in the server terminal.'):t('复制本机终端中 Pairing key: 后面的一串字符，粘贴到这里。','Paste the characters after Pairing key: in the local terminal.')}</p>
            <div className="node-pair">
              <input required aria-label={t('配对码','Pairing key')} aria-describedby="key-help" autoComplete="off"
                placeholder={t('粘贴配对码','Paste pairing key')} type="password" disabled={pending} value={form.key}
                onChange={e=>edit({...form,key:e.target.value.trim().replace(/^Pairing key:\s*/i,'')})}/>
              <button disabled={pending || !form.key} className="solid">{pending?t('连接中','Connecting'):t('连接','Connect')}</button>
            </div>
            <details>
              <summary>{t('高级设置 · 节点地址','Advanced · Node address')}</summary>
              <label>{t('节点地址','Endpoint')}
                <input type="url" required disabled={pending} value={form.url} onChange={e=>edit({url:e.target.value,key:''})}/>
              </label>
            </details>
          </form>
        </div>
      ) : (
        <>
          <h3>
            {state.host} · {state.paused ? t('已暂停接单', 'Paused') : t('在线', 'Connected')}
          </h3>
          <p>{state.image || state.mode}</p>
          <div className="toolRow">
            {(['host', 'doctor'] as const).map((task, i) => (
              <button
                className="outline"
                disabled={pending || state.paused || job?.status === 'running'}
                key={task}
                onClick={() => act(task)}
              >
                {i ? t('镜像自检', 'Check runtime') : t('检查资源', 'Check resources')}
              </button>
            ))}
            <button disabled={pending} onClick={() => act(state.paused ? 'resume' : 'pause')}>
              {state.paused ? t('恢复', 'Resume') : t('暂停接单', 'Pause')}
            </button>
            <button
              disabled={pending}
              onClick={() => {
                set(undefined)
                save({ ...form, key: '' })
                edit({ ...form, key: '' })
              }}
            >
              {t('断开', 'Disconnect')}
            </button>
          </div>
          {job && (
            <article>
              <strong>
                {job.status === 'running'
                  ? t('执行中', 'Running')
                  : job.status === 'completed'
                    ? t('已完成', 'Completed')
                    : t('未通过', 'Failed')}
              </strong>{' '}
              · {job.id} {job.elapsed_ms} {job.elapsed_ms !== undefined && 'ms'}
              {job.error && <p>{job.error}</p>}
              {output?.cpu_count && (
                <p>
                  {output.cpu_count} {t('核，磁盘可用', 'cores · Free disk')} {output.free_gib} GiB · Docker{' '}
                  {output.docker ? t('可用', 'available') : t('未安装', 'not installed')}
                </p>
              )}
              {output?.checks && (
                <>
                  <p>
                    {output.runtime_version} · {output.gpu?.devices?.join(' / ')}
                  </p>
                  {Object.entries(output.checks).map(([label, ok]) => (
                    <div key={label}>
                      {label} · {ok ? t('通过', 'OK') : t('未通过', 'Failed')}
                    </div>
                  ))}
                </>
              )}
            </article>
          )}
        </>
      )}
      {error && <p role="alert">{error}</p>}
    </>
  )
}

type CanvasProps = {
  doc: Doc
  mode: Skill
  view: View
  onView: (v: View) => void
  index: number | undefined
  setIndex: (v: number) => void
  close: () => void
  refs: Proof[]
  cite: (s: string) => void
  show: (s: Skill) => void
}
export function Canvas(p: CanvasProps) {
  const t = useText(),
    n = p.index ?? 0,
    item = cases[n]
  const summary = brief(p.doc, p.refs, t)
  const update = (zoom: number) => p.onView({ ...p.view, zoom: Math.max(0.5, Math.min(2.5, zoom)) })
  return (
    <section className="canvas-pane">
      <header>
        <select
          aria-label={t('研究视图', 'Research view')}
          value={p.mode}
          onChange={(e) => p.show(e.target.value as Skill)}
        >
          {commands
            .filter((c) => c[0] !== 'node')
            .map(([id, zh, en]) => (
              <option key={id} value={id}>
                {t(zh, en)}
              </option>
            ))}
        </select>
        <button aria-label={t('关闭画布', 'Close canvas')} onClick={p.close}>
          <X />
        </button>
      </header>
      <div className="canvas-body">
        {p.mode === 'view' && (
          <>
            <div className="toolRow">
              {cases.map((c, i) => (
                <button key={c.id} className={i === n ? 'active' : ''} onClick={() => p.setIndex(i)}>
                  {t(c.zh, c.en)}
                </button>
              ))}
            </div>
            <LookupCase name={item.id} accession={item.ref}/>
            <h2>
              {t(item.zh, item.en)} · {item.id}
            </h2>
            <a
              className="textlink"
              href={'https://www.ncbi.nlm.nih.gov/' + item.type + '/' + item.ref}
              target="_blank"
              rel="noreferrer"
            >
              {item.ref}
              <ArrowUpRight />
            </a>
            <div className="toolRow">
              <button
                className="solid"
                onClick={() => p.cite(item.id + ' · ' + item.ref + ' · ' + item.source)}
              >
                {t('引用视图', 'Cite view')}
              </button>
            </div>
          </>
        )}
        {p.mode === 'sources' && (
          <>
            {!p.refs.length && (
              <p>{t('这里会列出研究引用和对话中的 DOI。', 'Study references and DOIs will appear here.')}</p>
            )}
            {p.refs.map((ref, i) => (
              <article key={i}>
                <h3>{ref.title}</h3>
                <p>{ref.detail}</p>
                <div className="toolRow">
                  {ref.url && (
                    <a className="textlink" href={ref.url} target="_blank" rel="noreferrer">
                      {t('查看来源', 'Open source')}
                      <ArrowUpRight />
                    </a>
                  )}
                  <button onClick={() => p.cite(ref.title + ' ' + (ref.url || ''))}>
                    {t('引用并追问', 'Quote')}
                  </button>
                </div>
              </article>
            ))}
          </>
        )}
        {p.mode === 'brief' && (
          <>
            <button className="outline" onClick={() => exportText(p.doc.title + '.md', summary)}>
              {t('导出 Markdown', 'Export Markdown')}
            </button>
            <div className="markdown">
              <Markdown skipHtml components={{ img: () => null }}>
                {summary}
              </Markdown>
            </div>
          </>
        )}
      </div>
    </section>
  )
}
export function ModelPanel({
  initial,
  save,
  close,
}: {
  initial: Model
  save: (m: Model) => void
  close: () => void
}) {
  const t = useText(),
    [model, set] = useState(initial)
  const [error, fail] = useState('')
  return (
    <form
      onSubmit={async (e) => {
        e.preventDefault()
        try {
          const uri = new URL(model.url)
          if (
            uri.username ||
            uri.password ||
            uri.search ||
            uri.hash ||
            !['https:', 'http:'].includes(uri.protocol)
          )
            throw Error('URL')
          if (!model.model.trim()) throw Error('Model')
          if (desktop) await desktop.configure(model)
          save(model)
        } catch {
          fail(t('检查服务地址和系统凭据管理器', 'Check endpoint and OS keychain'))
        }
      }}
    >
      <h2>{t('选择模型', 'Model connection')}</h2>
      <p>
        {desktop
          ? t(
              '本机、校园网或商业 API，使用 OpenAI 兼容接口。',
              'Connect a local, campus or commercial OpenAI-compatible API.',
            )
          : t(
              '自带模型直接从浏览器连接，需服务商支持跨域。密钥仅本页有效。',
              'Direct browser access requires CORS. The key stays in this page.',
            )}
      </p>
      <div className="toolRow">
        {[
          ['本机', 'Local', 'http://127.0.0.1:11434/v1'],
          ['学校内网', 'Campus', ''],
          ['商业 API', 'Commercial', 'https://api.openai.com/v1'],
        ].map(([zh, en, url]) => (
          <button key={zh} type="button" className="outline" onClick={() => set({ url, key: '', model: '' })}>
            {t(zh, en)}
          </button>
        ))}
      </div>
      <label>
        {t('服务地址', 'Endpoint')}
        <input
          required
          type="url"
          value={model.url}
          placeholder="https://.../v1"
          onChange={(e) => set({ ...model, url: e.target.value, key: '' })}
        />
      </label>
      <label>
        {t('模型名称', 'Model')}
        <input required value={model.model} onChange={(e) => set({ ...model, model: e.target.value })} />
      </label>
      <label>
        {t('密钥（可选）', 'API key (optional)')}
        <input
          value={model.key}
          type="password"
          autoComplete="off"
          onChange={(e) => set({ ...model, key: e.target.value })}
        />
      </label>
      {error && <p>{error}</p>}
      <div className="toolRow">
        <button type="submit" className="solid">
          {t('使用此模型', 'Use model')}
        </button>
        {!desktop && (
          <button type="button" onClick={() => save({ url: '', model: '', key: '' })}>
            {t('使用平台模型', 'Use RingAgent')}
          </button>
        )}
        <button type="button" onClick={close}>
          {t('取消', 'Cancel')}
        </button>
      </div>
    </form>
  )
}
