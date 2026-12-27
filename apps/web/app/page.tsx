export default function Home() {
  return (
    <main className="min-h-screen bg-[#0a0a0a] text-white">
      {/* Navigation */}
      <nav className="fixed top-0 w-full z-50 bg-[#0a0a0a]/80 backdrop-blur-xl border-b border-white/5">
        <div className="max-w-7xl mx-auto px-6 h-16 flex justify-between items-center">
          <div className="flex items-center gap-2">
            <div className="w-8 h-8 bg-red-600 rounded-lg flex items-center justify-center">
              <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M18.364 18.364A9 9 0 005.636 5.636m12.728 12.728A9 9 0 015.636 5.636m12.728 12.728L5.636 5.636" />
              </svg>
            </div>
            <span className="text-lg font-bold tracking-tight">RUNTIME FENCE</span>
          </div>
          <div className="hidden md:flex items-center gap-8">
            <a href="/agents" className="text-sm text-gray-400 hover:text-white transition">Dashboard</a>
            <a href="/subscription" className="text-sm text-gray-400 hover:text-white transition">Pricing</a>
            <a href="/docs" className="text-sm text-gray-400 hover:text-white transition">Docs</a>
            <a href="https://github.com/RunTimeAdmin/runtime-fence-ai" target="_blank" className="text-sm text-gray-400 hover:text-white transition">GitHub</a>
            <a href="/agents" className="bg-red-600 hover:bg-red-500 text-sm font-medium px-4 py-2 rounded-lg transition">Get Started</a>
          </div>
        </div>
      </nav>

      {/* Hero Section */}
      <section className="relative pt-40 pb-20 overflow-hidden">
        <div className="absolute inset-0">
          <div className="absolute top-1/4 left-1/4 w-96 h-96 bg-red-600/20 rounded-full blur-[128px]" />
          <div className="absolute bottom-1/4 right-1/4 w-96 h-96 bg-purple-600/10 rounded-full blur-[128px]" />
        </div>
        <div className="relative max-w-7xl mx-auto px-6">
          <div className="max-w-3xl">
            <h1 className="text-5xl md:text-7xl font-bold tracking-tight mb-6">
              The kill switch<br />
              <span className="text-red-500">AI agents need.</span>
            </h1>
            <p className="text-xl text-gray-400 mb-10 max-w-xl">
              Enterprise-grade safety infrastructure for autonomous AI. 
              Check every action before it runs, and stop an agent from the dashboard.
            </p>
            <div className="flex flex-wrap gap-4">
              <a href="/docs" className="bg-red-600 hover:bg-red-500 font-semibold px-8 py-4 rounded-xl transition inline-flex items-center gap-2">
                Read the Docs
                <svg className="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M17 8l4 4m0 0l-4 4m4-4H3" /></svg>
              </a>
              <a href="https://github.com/RunTimeAdmin/runtime-fence-ai" target="_blank" className="bg-white/5 hover:bg-white/10 border border-white/10 font-semibold px-8 py-4 rounded-xl transition inline-flex items-center gap-2">
                <svg className="w-5 h-5" fill="currentColor" viewBox="0 0 24 24"><path fillRule="evenodd" d="M12 2C6.477 2 2 6.484 2 12.017c0 4.425 2.865 8.18 6.839 9.504.5.092.682-.217.682-.483 0-.237-.008-.868-.013-1.703-2.782.605-3.369-1.343-3.369-1.343-.454-1.158-1.11-1.466-1.11-1.466-.908-.62.069-.608.069-.608 1.003.07 1.531 1.032 1.531 1.032.892 1.53 2.341 1.088 2.91.832.092-.647.35-1.088.636-1.338-2.22-.253-4.555-1.113-4.555-4.951 0-1.093.39-1.988 1.029-2.688-.103-.253-.446-1.272.098-2.65 0 0 .84-.27 2.75 1.026A9.564 9.564 0 0112 6.844c.85.004 1.705.115 2.504.337 1.909-1.296 2.747-1.027 2.747-1.027.546 1.379.202 2.398.1 2.651.64.7 1.028 1.595 1.028 2.688 0 3.848-2.339 4.695-4.566 4.943.359.309.678.92.678 1.855 0 1.338-.012 2.419-.012 2.747 0 .268.18.58.688.482A10.019 10.019 0 0022 12.017C22 6.484 17.522 2 12 2z" clipRule="evenodd" /></svg>
                View on GitHub
              </a>
            </div>
          </div>
        </div>
      </section>

      {/* Code Preview */}
      <section className="py-24">
        <div className="max-w-7xl mx-auto px-6">
          <div className="grid md:grid-cols-2 gap-16 items-center">
            <div>
              <h2 className="text-3xl font-bold mb-4">One decorator<br />per risky action.</h2>
              <p className="text-gray-400 mb-6">
                Put it on any function your agent can call. 
                Works with OpenAI, Anthropic, LangChain, and any custom implementation.
              </p>
              <div className="space-y-4">
                <div className="flex items-start gap-3">
                  <div className="w-6 h-6 bg-green-500/20 rounded-full flex items-center justify-center flex-shrink-0 mt-0.5">
                    <svg className="w-3.5 h-3.5 text-green-500" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={3} d="M5 13l4 4L19 7" /></svg>
                  </div>
                  <span className="text-gray-300">Real-time behavioral monitoring</span>
                </div>
                <div className="flex items-start gap-3">
                  <div className="w-6 h-6 bg-green-500/20 rounded-full flex items-center justify-center flex-shrink-0 mt-0.5">
                    <svg className="w-3.5 h-3.5 text-green-500" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={3} d="M5 13l4 4L19 7" /></svg>
                  </div>
                  <span className="text-gray-300">Block lists, spending limits and working hours</span>
                </div>
                <div className="flex items-start gap-3">
                  <div className="w-6 h-6 bg-green-500/20 rounded-full flex items-center justify-center flex-shrink-0 mt-0.5">
                    <svg className="w-3.5 h-3.5 text-green-500" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={3} d="M5 13l4 4L19 7" /></svg>
                  </div>
                  <span className="text-gray-300">A kill switch that refuses every later action</span>
                </div>
              </div>
            </div>
            <div className="bg-[#111] rounded-2xl border border-white/10 overflow-hidden">
              <div className="flex items-center gap-2 px-4 py-3 bg-white/5 border-b border-white/5">
                <div className="flex gap-1.5">
                  <span className="w-3 h-3 rounded-full bg-red-500/80" />
                  <span className="w-3 h-3 rounded-full bg-yellow-500/80" />
                  <span className="w-3 h-3 rounded-full bg-green-500/80" />
                </div>
                <span className="text-xs text-gray-500 ml-2">agent.py</span>
              </div>
              <pre className="p-6 text-sm overflow-x-auto">
                <code>
                  <span className="text-gray-500"># Checked before every trade</span>{"\n"}
                  <span className="text-yellow-400">@fence.wrap_function</span>(<span className="text-green-400">&quot;trade&quot;</span>, <span className="text-green-400">&quot;exchange&quot;</span>){"\n"}
                  <span className="text-purple-400">def</span> <span className="text-blue-400">place_order</span>(symbol, amount):{"\n"}
                  {"    "}exchange.buy(symbol, amount){"\n"}
                  {"\n"}
                  <span className="text-gray-500"># Click Kill in the dashboard and</span>{"\n"}
                  <span className="text-gray-500"># the next place_order() is refused</span>{"\n"}
                </code>
              </pre>
            </div>
          </div>
        </div>
      </section>

      {/* Features */}
      <section className="py-24 bg-gradient-to-b from-transparent via-red-950/5 to-transparent">
        <div className="max-w-7xl mx-auto px-6">
          <div className="text-center mb-16">
            <h2 className="text-3xl font-bold mb-4">Defense in depth</h2>
            <p className="text-gray-400 max-w-2xl mx-auto">Limits, a kill switch and a record of what your agents did</p>
          </div>
          <div className="grid md:grid-cols-3 gap-6">
            {[
              { icon: "M9 12l2 2 4-4m5.618-4.016A11.955 11.955 0 0112 2.944a11.955 11.955 0 01-8.618 3.04A12.02 12.02 0 003 9c0 5.591 3.824 10.29 9 11.622 5.176-1.332 9-6.03 9-11.622 0-1.042-.133-2.052-.382-3.016z", title: "Runtime Fence", desc: "Checks each action against your block lists and limits before it runs" },
              { icon: "M18.364 18.364A9 9 0 005.636 5.636m12.728 12.728A9 9 0 015.636 5.636m12.728 12.728L5.636 5.636", title: "Kill Switch", desc: "Kill an agent in code or from the dashboard, and the fence refuses everything it tries next" },
              { icon: "M9 5H7a2 2 0 00-2 2v12a2 2 0 002 2h10a2 2 0 002-2V7a2 2 0 00-2-2h-2M9 5a2 2 0 002 2h2a2 2 0 002-2M9 5a2 2 0 012-2h2a2 2 0 012 2", title: "Action Log", desc: "Every check, with its risk score and the reasons it was blocked" },
              { icon: "M13 10V3L4 14h7v7l9-11h-7z", title: "Local Checks", desc: "Runs inside your Python process, with no model call and no server needed" },
              { icon: "M12 15v2m-6 4h12a2 2 0 002-2v-6a2 2 0 00-2-2H6a2 2 0 00-2 2v6a2 2 0 002 2zm10-10V7a4 4 0 00-8 0v4h8z", title: "Policy Files", desc: "Keep the rules in a YAML file, with separate limits for each agent" },
            ].map((f, i) => (
              <div key={i} className="bg-white/[0.02] border border-white/5 rounded-2xl p-6 hover:border-red-500/30 transition">
                <div className="w-12 h-12 bg-red-500/10 rounded-xl flex items-center justify-center mb-4">
                  <svg className="w-6 h-6 text-red-500" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                    <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5} d={f.icon} />
                  </svg>
                </div>
                <h3 className="text-lg font-semibold mb-2">{f.title}</h3>
                <p className="text-sm text-gray-400">{f.desc}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* CTA */}
      <section className="py-24 bg-gradient-to-b from-transparent via-red-950/5 to-transparent">
        <div className="max-w-7xl mx-auto px-6 text-center">
          <h2 className="text-4xl font-bold mb-4">Ready to secure your AI agents?</h2>
          <p className="text-gray-400 mb-4 max-w-xl mx-auto">
            Install the Python package, or run the API yourself.
          </p>
          <p className="text-sm text-gray-500 mb-10 max-w-xl mx-auto">
            The fence is free, open source and works offline.
          </p>
          <div className="flex flex-wrap gap-4 justify-center">
            <a href="/docs" className="bg-red-600 hover:bg-red-500 font-semibold px-8 py-4 rounded-xl transition">Read the Docs</a>
            <a href="/subscription" className="bg-white/5 hover:bg-white/10 border border-white/10 font-semibold px-8 py-4 rounded-xl transition">View Pricing</a>
          </div>
        </div>
      </section>

      {/* Footer */}
      <footer className="border-t border-white/5 py-12">
        <div className="max-w-7xl mx-auto px-6">
          <div className="flex flex-col md:flex-row justify-between items-center gap-6">
            <div className="flex items-center gap-2">
              <div className="w-6 h-6 bg-red-600 rounded flex items-center justify-center">
                <svg className="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M18.364 18.364A9 9 0 005.636 5.636m12.728 12.728A9 9 0 015.636 5.636m12.728 12.728L5.636 5.636" /></svg>
              </div>
              <span className="text-sm text-gray-400">© 2026 Runtime Fence</span>
            </div>
            <div className="flex items-center gap-8">
              <a href="https://github.com/RunTimeAdmin/runtime-fence-ai" target="_blank" className="text-sm text-gray-500 hover:text-white transition">GitHub</a>
              <a href="/subscription" className="text-sm text-gray-500 hover:text-white transition">Pricing</a>
              <a href="/agents" className="text-sm text-gray-500 hover:text-white transition">Dashboard</a>
            </div>
          </div>
        </div>
      </footer>
    </main>
  );
}