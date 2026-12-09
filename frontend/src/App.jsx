import { useCallback, useEffect, useMemo, useState } from 'react'

const tabs = ['队册廊', '水位牌', '入队席', '出队席', '波迹屏', '综合哨', '演阵表', '机况条']
const DEPTH_OF = { 0: 8, 1: 16, 2: 32 }

async function api(path, opts) {
  const res = await fetch(path, {
    headers: { 'Content-Type': 'application/json' },
    ...opts,
  })
  if (!res.ok) {
    const t = await res.text()
    throw new Error(t || res.statusText)
  }
  return res.json()
}

function Badge({ ok, text }) {
  return <span className={`badge ${ok ? 'ok' : 'bad'}`}>{text}</span>
}

function LevelGauge({ level, depth = 32, legal = true }) {
  const num = Number(level) || 0
  const pct = legal ? Math.max(0, Math.min(100, (num / depth) * 100)) : 100
  return (
    <div className="gauge-wrap">
      <div className="label">水位柱{legal ? '' : '（越界）'}</div>
      <div className="gauge" aria-hidden="true">
        <div className={`gauge-fill ${legal ? '' : 'blow'}`} style={{ height: `${pct}%` }} />
      </div>
      <div className="gauge-meta">{level ?? '-'} / {depth}</div>
    </div>
  )
}

export default function App() {
  const [tab, setTab] = useState('队册廊')
  const [busy, setBusy] = useState(false)
  const [flash, setFlash] = useState('')
  const [status, setStatus] = useState(null)
  const [catalog, setCatalog] = useState(null)
  const [level, setLevel] = useState(null)
  const [wave, setWave] = useState(null)
  const [waveMode, setWaveMode] = useState('green')
  const [limits, setLimits] = useState(null)
  const [synth, setSynth] = useState(null)
  const [drills, setDrills] = useState([])
  const [drillRows, setDrillRows] = useState([])
  const [exportText, setExportText] = useState('')
  const [exports_, setExports] = useState([])

  const depthHint = useMemo(() => {
    const last = (wave?.节拍 || []).slice(-1)[0]
    if (!last) return 32
    return DEPTH_OF[last.深度档] ?? 32
  }, [wave])

  const markerByCycle = useMemo(() => {
    const m = new Map()
    for (const mk of wave?.标记 || []) {
      const arr = m.get(mk.节拍) || []
      arr.push(mk)
      m.set(mk.节拍, arr)
    }
    return m
  }, [wave])

  const refreshStatus = useCallback(async () => {
    setStatus(await api('/api/status'))
  }, [])

  const loadTab = useCallback(
    async (name) => {
      setBusy(true)
      setFlash('')
      try {
        if (name === '机况条' || name === '队册廊') await refreshStatus()
        if (name === '队册廊') setCatalog(await api('/api/catalog'))
        if (name === '水位牌' || name === '入队席' || name === '出队席') {
          setLevel(await api('/api/level'))
          setWave(await api('/api/wave?模式=green'))
        }
        if (name === '波迹屏') setWave(await api(`/api/wave?模式=${waveMode}`))
        if (name === '综合哨') {
          const r = await api('/api/limits')
          setLimits(r.门槛)
        }
        if (name === '演阵表') {
          const d = await api('/api/drills')
          setDrills(d.演阵 || [])
        }
        const ex = await api('/api/export/list')
        setExports(ex.导出 || [])
      } catch (e) {
        setFlash(String(e.message || e))
      } finally {
        setBusy(false)
      }
    },
    [refreshStatus, waveMode],
  )

  useEffect(() => {
    loadTab(tab)
  }, [tab, loadTab])

  useEffect(() => {
    refreshStatus().catch(() => {})
  }, [refreshStatus])

  async function runSim(mode = 'green') {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/sim/run', { method: 'POST', body: JSON.stringify({ 模式: mode }) })
      const s = r.仿真
      if (mode === 'green') {
        setLevel({
          水位: s?.末态水位,
          满: s?.末态满,
          空: s?.末态空,
          当前深度: DEPTH_OF[s?.末态深度档] ?? 32,
          水位合法: s?.非法水位条数 === 0,
          仿真通过: s?.通过,
          说明: s?.日志摘要,
        })
      }
      if (tab === '波迹屏' || mode === waveMode) {
        setWave({ 节拍: s?.节拍 || [], 标记: s?.标记 || [], 回绕核对: s?.回绕核对, 摘要: s?.日志摘要, 通过: s?.通过, 模式: mode })
      }
      setLimits(r.门槛)
      setFlash(
        `${mode === 'red' ? '红态对照' : '绿态仿真'} · ${s?.通过 ? '通过' : '未过'} · 非法水位 ${s?.非法水位条数} · 乱序 ${s?.乱序条数} · ${s?.耗时毫秒} ms`,
      )
      await refreshStatus()
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function switchWaveMode(mode) {
    setWaveMode(mode)
    setBusy(true)
    setFlash('')
    try {
      setWave(await api(`/api/wave?模式=${mode}`))
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function runSynth() {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/synth/run', { method: 'POST' })
      setSynth(r.综合)
      setLimits(r.门槛)
      setFlash(r.综合?.通过 ? `综合通过 · 锁存告警 ${r.综合?.锁存告警}` : r.综合?.说明)
      await refreshStatus()
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function runDrill(code) {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/drill/run', { method: 'POST', body: JSON.stringify({ 编号: code }) })
      setDrillRows((prev) => [r.结果, ...prev].slice(0, 24))
      setLimits(r.门槛)
      setFlash(`${r.结果.标题} · ${r.结果.核对通过 ? '核对通过' : '未过'}`)
      await refreshStatus()
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function runAllDrills() {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/drill/run-all', { method: 'POST' })
      setDrillRows(r.明细 || [])
      setLimits(r.门槛)
      setFlash(`整批演阵 · 未过 ${r.未过条数} · 耗时 ${r.耗时毫秒} ms`)
      await refreshStatus()
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  async function exportSummary(mode) {
    setBusy(true)
    setFlash('')
    try {
      const r = await api('/api/export/summary', { method: 'POST', body: JSON.stringify({ 模式: mode }) })
      setExportText(r.正文 || '')
      setExports((await api('/api/export/list')).导出 || [])
      setFlash(
        `${mode === 'red' ? '红态' : '绿态'}摘要已导出 · ${r.整包通过 ? '门闩全过' : '含红态炸数'} · ${r.文件.split('/').pop()}`,
      )
    } catch (e) {
      setFlash(String(e.message || e))
    } finally {
      setBusy(false)
    }
  }

  const headCopy = {
    队册廊: '三套环深入册。点开水位牌看柱位，再到波迹屏对节拍。',
    水位牌: '满、空与当前水位。绿态长波回绕后水位仍须落在零到当前深度。',
    入队席: '写口激励看水位是否抬升；满时不得再涨。',
    出队席: '读口激励看水位是否回落；空时不得再降。',
    波迹屏: '多圈回波长波时间线。可切红态对照看炸数，回绕/切档/非法水位均有标记。',
    综合哨: '综合锁存检查与耗时门闩。任一门红整次未完成。',
    演阵表: '内置满空、水位与回绕长波演阵。跑完再回综合哨核对。',
    机况条: '服务计数与工具链就绪。仿真、红态对照、综合次数分列。',
  }

  const isRed = waveMode === 'red'

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand-mark">
          <h1>环队</h1>
          <span>同步环形队列观测台 · 回绕长波</span>
        </div>
        <div className="live-chips">
          <span className={`chip ${status?.仿真器就绪 ? 'on' : 'off'}`}>
            仿真器 {status?.仿真器就绪 ? '就绪' : '未就绪'}
          </span>
          <span className={`chip ${status?.综合器就绪 ? 'on' : 'off'}`}>
            综合器 {status?.综合器就绪 ? '就绪' : '未就绪'}
          </span>
          <span className="chip">仿真 {status?.仿真次数 ?? 0}</span>
          <span className="chip">红态 {status?.红态仿真次数 ?? 0}</span>
          <span className="chip">综合 {status?.综合次数 ?? 0}</span>
        </div>
      </header>

      <div className="workspace">
        <nav className="rail" aria-label="观测面">
          {tabs.map((name) => (
            <button key={name} type="button" className={tab === name ? 'on' : ''} onClick={() => setTab(name)}>
              {name}
            </button>
          ))}
        </nav>

        <main className="stage">
          <div className="stage-head">
            <div>
              <h2>{tab}</h2>
              <p>{headCopy[tab]}</p>
            </div>
            <div className="ops">
              {(tab === '水位牌' || tab === '入队席' || tab === '出队席' || tab === '波迹屏') && (
                <>
                  <button className="btn" disabled={busy} onClick={() => runSim('green')}>跑绿态仿真</button>
                  {tab === '波迹屏' && (
                    <button className="btn danger" disabled={busy} onClick={() => runSim('red')}>跑红态对照</button>
                  )}
                </>
              )}
              {tab === '综合哨' && (
                <>
                  <button className="btn" disabled={busy} onClick={runSynth}>跑综合</button>
                  <button className="btn ghost" disabled={busy} onClick={() => runSim('green')}>跑仿真</button>
                </>
              )}
              {(tab === '波迹屏' || tab === '综合哨') && (
                <>
                  <button className="btn ghost" disabled={busy} onClick={() => exportSummary('green')}>导出绿态摘要</button>
                  <button className="btn ghost danger" disabled={busy} onClick={() => exportSummary('red')}>导出红态摘要</button>
                </>
              )}
              {tab === '演阵表' && (
                <button className="btn" disabled={busy} onClick={runAllDrills}>跑全部演阵</button>
              )}
              <button className="btn ghost" disabled={busy} onClick={() => loadTab(tab)}>刷新本面</button>
            </div>
          </div>

          {tab === '队册廊' && (
            <div className="slot-grid">
              {(catalog?.实例 || []).map((p) => (
                <article className="slot" key={p.编号}>
                  <span className="code">{p.编号}</span>
                  <strong>{p.队名}</strong>
                  <dl>
                    <dt>深度</dt><dd>{p.深度}</dd>
                    <dt>位宽</dt><dd>{p.位宽}</dd>
                    <dt>几乎满线</dt><dd>{p.几乎满线}</dd>
                    <dt>几乎空线</dt><dd>{p.几乎空线}</dd>
                  </dl>
                  <p className="note">{p.说明}</p>
                </article>
              ))}
            </div>
          )}

          {(tab === '水位牌' || tab === '入队席' || tab === '出队席') && (
            <div className="layout-split">
              <LevelGauge level={level?.水位} depth={level?.当前深度 || depthHint} legal={level?.水位合法 !== false} />
              <div>
                <div className="meter-row">
                  <div className="meter">
                    <span className="k">水位</span>
                    <span className={`v ${level?.水位合法 === false ? 'bad' : ''}`}>{level?.水位 ?? '-'}</span>
                  </div>
                  <div className="meter">
                    <span className="k">{tab === '出队席' ? '空' : '满'}</span>
                    <span className="v">{tab === '出队席' ? (level?.空 ?? '-') : (level?.满 ?? '-')}</span>
                  </div>
                  <div className="meter">
                    <span className="k">水位合法</span>
                    <span className={`v ${level?.水位合法 ? 'ok' : 'bad'}`}>
                      {level?.水位合法 === undefined ? '-' : level.水位合法 ? '合法' : '炸数'}
                    </span>
                  </div>
                </div>
                <p className="note">
                  {tab === '入队席' && '对照波迹屏里写使能=是的节拍，核对水位是否按入队上升。'}
                  {tab === '出队席' && '对照波迹屏里读使能=是的节拍，核对水位是否按出队下降。'}
                  {tab === '水位牌' && (level?.说明 || '尚未跑仿真时，打开本面会自动取水位。')}
                </p>
              </div>
            </div>
          )}

          {tab === '波迹屏' && (
            <>
              <div className="mode-bar">
                <button className={`seg ${!isRed ? 'on' : ''}`} disabled={busy} onClick={() => switchWaveMode('green')}>
                  绿态 · 回绕安全
                </button>
                <button className={`seg red ${isRed ? 'on' : ''}`} disabled={busy} onClick={() => switchWaveMode('red')}>
                  红态 · 回绕炸数对照
                </button>
                <span className="note">
                  {wave?.摘要} · 回绕 {wave?.标记?.filter((m) => m.类型 === '回绕').length || 0} 次
                  {isRed && ` · 非法水位 ${wave?.标记?.filter((m) => m.类型 === '非法水位').length || 0} 条`}
                </span>
              </div>
              <div className="wave-board">
                <table>
                  <thead>
                    <tr>
                      <th>节拍</th>
                      <th>档</th>
                      <th>写</th>
                      <th>写数据</th>
                      <th>读</th>
                      <th>读数据</th>
                      <th>满</th>
                      <th>空</th>
                      <th>水位</th>
                      <th>标记</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(wave?.节拍 || []).slice(-80).map((r) => {
                      const marks = markerByCycle.get(r.节拍) || []
                      const illegal = marks.some((m) => m.类型 === '非法水位')
                      const depth = DEPTH_OF[r.深度档] ?? 32
                      const outOfRange = r.水位 < 0 || r.水位 > depth
                      return (
                        <tr key={`${r.节拍}-${r.深度档}-${r.写数据}-${r.读数据}`} className={illegal || outOfRange ? 'row-bad' : ''}>
                          <td>{r.节拍}</td>
                          <td>{r.深度档}</td>
                          <td>{r.写使能}</td>
                          <td>{r.写数据}</td>
                          <td>{r.读使能}</td>
                          <td>{r.读数据}</td>
                          <td>{r.满}</td>
                          <td>{r.空}</td>
                          <td className={outOfRange ? 'cell-bad' : ''}>{r.水位}</td>
                          <td className="mark-cell">
                            {marks.map((m, i) => (
                              <span key={i} className={`mk ${m.类型 === '非法水位' || m.类型 === '乱序' ? 'mk-bad' : m.类型 === '回绕' ? 'mk-wrap' : 'mk-switch'}`}>
                                {m.类型 === '回绕' ? `${m.指针 === '写指针' ? '写' : '读'}回绕#${m.第几次}` : m.类型 === '切档' ? `切档${m.原档}→${m.新档}` : m.类型 === '非法水位' ? `炸数${m.水位}>${m.深度}` : '乱序'}
                              </span>
                            ))}
                          </td>
                        </tr>
                      )
                    })}
                    {!(wave?.节拍 || []).length && (
                      <tr><td colSpan={10}>尚未跑仿真，或节拍为空。</td></tr>
                    )}
                  </tbody>
                </table>
              </div>
              {exports_.length > 0 && (
                <div className="export-list">
                  <strong>已落盘导出（红绿分文件、时间戳可分）：</strong>
                  {exports_.map((e) => (
                    <span key={e.文件} className={`file-chip ${e.文件.includes('红态') ? 'red' : 'green'}`}>{e.文件} · {e.时间}</span>
                  ))}
                </div>
              )}
              {exportText && <div className="export-box">{exportText}</div>}
            </>
          )}

          {tab === '综合哨' && (
            <>
              {synth && (
                <div className="meter-row">
                  <div className="meter">
                    <span className="k">锁存告警</span>
                    <span className={`v ${synth.锁存告警 ? 'bad' : 'ok'}`}>{synth.锁存告警}</span>
                  </div>
                  <div className="meter">
                    <span className="k">综合耗时</span>
                    <span className="v">{synth.耗时毫秒} ms</span>
                  </div>
                </div>
              )}
              <table className="plain-table">
                <thead>
                  <tr><th>门闩</th><th>结果</th><th>说明</th></tr>
                </thead>
                <tbody>
                  {limits &&
                    Object.entries(limits).map(([k, g]) => (
                      <tr key={k}>
                        <td>{k}</td>
                        <td><Badge ok={!!g.通过} text={g.通过 ? '通过' : '未过'} /></td>
                        <td>{g.说明}</td>
                      </tr>
                    ))}
                </tbody>
              </table>
              {exportText && <div className="export-box">{exportText}</div>}
            </>
          )}

          {tab === '演阵表' && (
            <div className="twin">
              <table className="plain-table">
                <thead>
                  <tr><th>编号</th><th>标题</th><th>期望</th><th /></tr>
                </thead>
                <tbody>
                  {drills.map((d) => (
                    <tr key={d.编号} className={d.编号 >= 'A13' ? 'drill-wrap' : ''}>
                      <td>{d.编号}</td>
                      <td>
                        <div>{d.标题}</div>
                        <div className="note">{d.说明}</div>
                      </td>
                      <td>{d.期望}</td>
                      <td>
                        <button className="btn ghost" disabled={busy} onClick={() => runDrill(d.编号)}>跑演阵</button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <div>
                <h2 style={{ margin: '0 0 0.55rem', fontSize: '1.1rem' }}>最近结果</h2>
                {!drillRows.length && <p className="note">尚未跑演阵。</p>}
                <table className="plain-table">
                  <thead>
                    <tr><th>编号</th><th>结果</th><th>说明</th></tr>
                  </thead>
                  <tbody>
                    {drillRows.map((r, i) => (
                      <tr key={`${r.编号}-${i}`}>
                        <td>{r.编号}</td>
                        <td><Badge ok={!!r.核对通过} text={r.核对通过 ? '通过' : '未过'} /></td>
                        <td>{r.说明}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {tab === '机况条' && status && (
            <div className="meter-row">
              <div className="meter"><span className="k">仿真次数</span><span className="v">{status.仿真次数}</span></div>
              <div className="meter"><span className="k">红态仿真次数</span><span className="v">{status.红态仿真次数}</span></div>
              <div className="meter"><span className="k">综合次数</span><span className="v">{status.综合次数}</span></div>
              <div className="meter"><span className="k">演阵次数</span><span className="v">{status.演阵次数}</span></div>
              <div className="meter"><span className="k">进程异常</span><span className={`v ${status.进程异常 ? 'bad' : 'ok'}`}>{status.进程异常}</span></div>
              <div className="meter">
                <span className="k">仿真器</span>
                <span className={`v ${status.仿真器就绪 ? 'ok' : 'bad'}`}>{status.仿真器就绪 ? '就绪' : '未就绪'}</span>
              </div>
              <div className="meter">
                <span className="k">综合器</span>
                <span className={`v ${status.综合器就绪 ? 'ok' : 'bad'}`}>{status.综合器就绪 ? '就绪' : '未就绪'}</span>
              </div>
            </div>
          )}

          {flash && <p className="flash">{flash}</p>}
        </main>
      </div>
    </div>
  )
}
