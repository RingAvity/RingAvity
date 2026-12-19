import {useQuery} from '@tanstack/react-query'
import {coordinates,Pending} from './ScientificViews'
import { Setup } from './Setup'
import { loginPath } from '../routes'
import { useState,useEffect } from 'react'
import {
  ArrowUpRight,
  ArrowRight,
  Download,
  Globe2,
  Moon,
  Sun,
  RotateCcw,
  PanelTop,
  BookOpen,
  MonitorDown,
  Move3d,
} from 'lucide-react'
import { Trace, cases, initialView } from './Trace'
import { useText } from '../i18n'
import { Brand, caseUrl } from './common'


const repo = 'https://github.com/RingAvity/RingAvity'
export function ThemeTools({
  dark,
  lang,
  toggleDark,
  toggleLang,
  labels,
}: ThemeProps & { labels?: boolean }) {
  const t = useText()
  return (
    <>
      <button onClick={toggleLang} aria-label={t('切换语言', 'Change language')}>
        {!labels && <Globe2 />}
        {labels ? t('切换至英文', 'Switch to Chinese') : lang === 'zh' ? 'EN' : '中'}
      </button>
      <button onClick={toggleDark} aria-label={t('切换主题', 'Change theme')}>
        {!labels && (dark ? <Sun /> : <Moon />)}
        {labels && (dark ? t('浅色模式', 'Light mode') : t('深色模式', 'Dark mode'))}
      </button>
    </>
  )
}
export type ThemeProps = { dark: boolean; lang: string; toggleDark: () => void; toggleLang: () => void }
function Introduction(){
  const t=useText()
  const [n,set]=useState(0)
  const labels=[t('追溯香气的来源','Trace a scent'),t('读懂三维结构','Explore 3D structures'),t('对照文献和路径','Compare papers and pathways')]
  useEffect(()=>{
    const reduced=matchMedia('(prefers-reduced-motion: reduce)')
    const timer=setInterval(()=>{if(!reduced.matches&&!document.hidden)set(v=>(v+1)%3)},3800)
    return ()=>clearInterval(timer)
  },[])
  return <h2 className="flip-title"><span key={n}>{labels[n]}</span></h2>
}
export default function Portal({ settings, user }: { settings: ThemeProps; user?: string }) {
  const t = useText()
  const [view, setView] = useState(initialView)
  const path = location.pathname.replace(/\/$/, '')
  const featured=useQuery({queryKey:['featured-model',user,'Q56WD9'],queryFn:()=>coordinates('Q56WD9'),enabled:!path,staleTime:0,gcTime:0,retry:1})
  return (
    <div className="portal">
      <header>
        <Brand />
        <nav>
          <a href="/guide">{t('使用指南', 'Guide')}</a>
          <a href="/download">{t('下载', 'Download')}</a>
          <ThemeTools {...settings} />
          <a className="sign" href={user ? '/projects' : loginPath()}>
            {user || t('登录', 'Sign in')}
          </a>
        </nav>
      </header>
      {!path ? (
        <main>
          <section className="hero">
            <div className="intro">
              <h1>RingAvity</h1>
              <Introduction/>
              <p>
                {t(
                  '植物芳香酶研究工作台。查阅文献、观察结构，和 RingAgent 一起比较研究方案。',
                  'A workbench for plant aroma research. Explore papers, structures and proposals with RingAgent.',
                )}
              </p>
              <div className="cta">
                <a className="solid" href="/workspace">
                  {t('在线工作台', 'Open workspace')}
                  <ArrowRight />
                </a>
                <a className="outline" href="/download">
                  <Download />
                  {t('下载客户端', 'Get the app')}
                </a>
                <a className="outline" href="/skills">Skill / MCP</a>
              </div>
              <a href="/runtime" className="runtime">
                {t('下载计算节点镜像', 'Compute runtime')}
                <ArrowUpRight />
              </a>
            </div>
            <div className="exhibit">
              <div className="orbit" />
              {featured.data ? <>
                <Trace points={featured.data.points} view={view} onView={setView}
                   label={t('旋转 Q56WD9 三维结构','Rotate the Q56WD9 structure')}/>
                <a className="legend" href={featured.data.url} target="_blank" rel="noreferrer">
                  {featured.data.model} · {t('AlphaFold 预测结构','AlphaFold prediction')} ↗
                </a>
                <button onClick={() => setView(initialView)} aria-label={t('重置视角', 'Reset view')}>
                  <RotateCcw />
                </button>
              </> : featured.isPending ? <Pending/> : <button onClick={()=>featured.refetch()}>{t('重新获取结构','Retry loading structure')}</button>}
            </div>
          </section>
          <div className="shelfTitle">
            <h3>{t('探索研究案例', 'Explore cases')}</h3>
            <a href="/workspace">
              {t('新建研究', 'Start a study')}
              <ArrowUpRight />
            </a>
          </div>
          <div className="gallery">
            {cases.map((c, i) => (
              <a key={c.id} href={caseUrl(i)}>
                <div>
                  <strong>
                    {t(c.zh, c.en)} · {c.id}
                  </strong>
                  <p style={{margin:'6px 0 0',color:'var(--sub)'}}>{c.ref}</p>
                </div>
                <ArrowUpRight />
              </a>
            ))}
          </div>
        </main>
      ) : (
        <Resources path={path} />
      )}
      <SiteFooter/>
    </div>
  )
}
function Resources({ path }: { path: string }) {
  const t = useText()
  const runtime = path === '/runtime',
    guide = path === '/guide'
  return (
    <main className={path==='/skills'||runtime?'resources connect-page':'resources'}>
      <a className="textlink" href="/">
        ← RingAvity
      </a>
      <h1>
        {path==='/skills'?t('一句话接入 RingAvity','Connect RingAvity in one line'):guide
          ? t('使用指南', 'Quick start')
          : runtime
            ? t('计算节点镜像', 'Compute runtime')
            : t('本地 Harness 客户端', 'Local Harness client')}
      </h1>
      {path==='/skills'?<><p>{t('把文献和数据库检索带进你常用的编程工具。','Search papers and databases from your coding assistant.')}</p><Setup/></>:guide ? (
        <>
          {[
            [
              t('打开一个案例', 'Open a case'),
              t(
                '选择研究对象，查看数据库记录。点击「引用视图」把来源带到对话。',
                'Choose a record and cite its source in the conversation.',
              ),
              caseUrl(0),
            ],
            [
              t('开始对话', 'Start a conversation'),
              t(
                '打开工作台就能免费提问。登录后还可以跨设备同步对话。',
                'Ask questions for free. Sign in to sync chats across devices.',
              ),
              '/workspace',
            ],
            [
              t('整理资料', 'Organize sources'),
              t(
                '输入 /sources 查看当前对话引用的文献和数据库记录。',
                'Use /sources to see papers and database records cited in the conversation.',
              ),
              '/workspace',
            ],
            [
              t('调用技能', 'Use skills'),
              t(
                '输入 /brief 后加问题，例如「/brief 把这轮对话整理成三句话」。/view、/node 也可单独使用。',
                'Try /brief followed by a question. Other shortcuts include /view and /node.',
              ),
              '/workspace',
            ],
            [
              t('找回项目', 'Resume a study'),
              t('选取项目继续对话或导出对话。', 'Resume a conversation or export a chat.'),
              '/projects',
            ],
          ].map(([a, b, c]) => (
            <a className="resource" href={c} key={c}>
              <BookOpen />
              <div>
                <strong>{a}</strong>
                <p>{b}</p>
              </div>
              <ArrowRight />
            </a>
          ))}
        </>
      ) : runtime ? (
        <>
          <Setup node/>
          <a className="resource" href="/api/v1/downloads/ringavity-runtime-docker-1.0.0-cu124.tar.zst" download="ringavity-runtime-docker-1.0.0-cu124.tar.zst">
            <Download/>
            <strong>{t('下载计算节点镜像','Download compute image')}</strong>
            <span>Docker · 1.0.0 · 6.47 GB</span>
          </a>
          <details className="image-install"><summary>{t('校验和导入镜像','Verify and load the image')}</summary>
            <p>SHA-256</p><code>9d72b152e2fa10601edae19a8331760e069dcac8937045809874fd81518950a3</code>
            <p>{t('在下载目录打开终端，运行：','Run from the download directory:')}</p>
            <code>docker load -i ringavity-runtime-docker-1.0.0-cu124.tar.zst</code>
          </details>

          <a className="resource" href="/workspace?nodes=1">
            {t('配对我的节点', 'Connect a node')}
            <ArrowRight />
          </a>
        </>
      ) : (
        <>
          <p>
            {t(
              '项目保存在本机，自由连接本机模型、学校内网或商业 API。',
              'Keep projects on your computer. Connect to a local, campus or commercial model.',
            )}
          </p>
          {['Windows x64', 'macOS · Apple silicon', 'Linux x64', 'MCP + Skills'].map((platform, i) => {
            const filename=['RingAvity-win32-x64.zip','RingAvity-darwin-arm64.zip','RingAvity-linux-x64.tar.gz'][i]
            const download=filename ? '/api/v1/downloads/'+filename : ''
            return (
              <a className="resource" key={platform} href={download || '/skills'} download={filename || undefined}>
                {i === 3 ? <PanelTop /> : <MonitorDown />}
                <strong>{platform}</strong>
                {!download && <span>{t('配置方法','Set up')}</span>}
                {download ? <Download /> : <ArrowRight />}
              </a>
            )
          })}
          <a href="/runtime" className="runtime">
            <Move3d />
            {t('计算节点镜像', 'Compute runtime')}
            <ArrowRight />
          </a>
        </>
      )}
    </main>
  )
}

export function SiteFooter({workspace=false}:{workspace?:boolean}){
  const t=useText()
  return (
      <footer className="site-footer">
        <span>© RingAvity</span>
        <div>{workspace
          ? <span>{t('AI可能会出错','AI can make mistakes')}</span>
          : <a href="mailto:contact@ringavity.org">contact@ringavity.org</a>}</div>
        <a href={repo} target="_blank" rel="noreferrer">
          <svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
            <path d="M12 .3a12 12 0 0 0-3.8 23.39c.6.11.82-.26.82-.58v-2.24c-3.34.73-4.04-1.42-4.04-1.42-.55-1.39-1.34-1.76-1.34-1.76-1.09-.74.08-.73.08-.73 1.21.09 1.84 1.24 1.84 1.24 1.07 1.84 2.81 1.31 3.49 1 .11-.78.42-1.31.76-1.61-2.67-.3-5.47-1.33-5.47-5.93 0-1.31.47-2.38 1.24-3.22-.12-.3-.54-1.53.12-3.18 0 0 1.01-.32 3.3 1.23a11.5 11.5 0 0 1 6 0c2.29-1.55 3.3-1.23 3.3-1.23.66 1.65.24 2.88.12 3.18a4.6 4.6 0 0 1 1.24 3.22c0 4.61-2.81 5.62-5.49 5.92.43.37.82 1.1.82 2.22v3.31c0 .32.22.7.83.58A12 12 0 0 0 12 .3" />
          </svg>
          GitHub
        </a>
      </footer>
  )
}
