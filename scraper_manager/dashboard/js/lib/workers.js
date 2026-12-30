// Text from a worker's row and its latest heartbeat reply; markup reaches these as $worker.

// Latest heartbeat reply; defaults before the first one
export function report(worker) {
  const reply = worker.status_report || {};
  return {
    checks: reply.checks || [],
    containers: (reply.docker && reply.docker.containers) || [],
    providers: reply.providers || null,
    docker: reply.docker || null,
    system: reply.system || null,
  };
}

// true when a provider API is down; null before the first reply
export function providerDown(worker) {
  const providers = report(worker).providers;
  return providers ? Object.values(providers).some((p) => !p.api_up) : null;
}

// 1 entry per provider from hello, with its API state from the last heartbeat
export function providersText(worker) {
  const providers = report(worker).providers || {};
  const names = worker.providers && worker.providers.length ? worker.providers : Object.keys(providers);
  if (!names.length) {
    return 'unknown';
  }
  return names
    .map((name) => {
      const p = providers[name];
      if (!p) {
        return `${name} unknown`;
      }
      return p.api_up ? `${name} up, ${p.latency_ms} ms` : `${name} down`;
    })
    .join('; ');
}

export function dockerText(worker) {
  const docker = report(worker).docker;
  return docker ? docker.overall : 'unknown';
}

export function systemText(worker) {
  const system = report(worker).system;
  if (!system) {
    return '';
  }
  const load = system.load_avg ? system.load_avg[0] : '?';
  return `load ${load} on ${system.cpu_count} CPUs, ${system.memory_available_mb} of ${system.memory_total_mb} MB memory free, ${system.disk_free_gb} of ${system.disk_total_gb} GB disk free`;
}

export function servedText(worker) {
  return `${worker.jobs_completed} completed, ${worker.jobs_failed} failed, ${worker.jobs_rejected} refused`;
}

// The proxy the server sets on the worker
export function proxyText(worker) {
  const proxy = worker.proxy;
  if (!proxy) {
    return 'none set here';
  }
  return `${proxy.name || 'removing'}, ${proxy.state}`;
}

// Slots in use as a % of the worker's concurrency
export function slotsPct(worker) {
  return worker.concurrency ? Math.min(100, (worker.pending / worker.concurrency) * 100) : 0;
}

// Offline and disabled cards show dimmed
export function isDim(worker) {
  return worker.status === 'offline' || worker.status === 'disabled';
}

export const workers = { report, providerDown, providersText, dockerText, systemText, servedText, proxyText, slotsPct, isDim };
