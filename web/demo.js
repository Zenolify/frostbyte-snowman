// Browser-only rehearsal. A replay never sends control requests to a VM.
export class DemoStation {
  constructor(now = Date.now()) {
    this.now = now;
    this.mode = 'demo';
    this.host = 'northpole-01';
    this.driver = 'local';
    this.auto = true;
    this.paused = false;
    this.high = this.low = this.heat = this.sequence = 0;
    this.events = [];
    this.history = Array.from({length: 45}, (_, i) => this.reading(now - (44-i)*2000, i));
    this.add('system', 'Demo station online', 'The snow field is running on sample data.');
    this.add('diary', 'Diary entry saved', 'Frostbyte recorded a quiet spell on the server.');
  }
  reading(t, i) {
    return {cpu: Math.round(24 + 7*Math.sin(i*.84) + 3*Math.sin(i*2.5)), ram: Math.round(42+3*Math.sin(i*.49)), disk: 36, uptime: 302400 + i*2, at:new Date(t).toISOString()};
  }
  add(kind, title, detail) {
    this.events.unshift({id: ++this.sequence, at:new Date(this.now).toISOString(), kind, title, detail});
    this.events.length = Math.min(this.events.length,32);
  }
  advance(now = Date.now()) {
    this.now = now;
    const prev = this.history.at(-1);
    const m = this.reading(now, (prev.uptime - 302400)/2+1);
    if (this.heat) {
      m.cpu = this.paused ? [44,48,52][this.low % 3] : 90 + this.high % 5;
      this.heat--;
    }
    this.history.push(m);
    if (this.history.length > 60) this.history.shift();
    this.high = m.cpu >= 80 ? this.high+1 : 0;
    this.low = m.cpu <= 55 ? this.low+1 : 0;
    if (this.paused && this.low >= 3) {
      this.paused = false;
      this.heat = 0;
      this.add('repair','Diary resumed','Three cool readings. The diary is running again.');
    } else if (this.high >= 3 && this.auto && !this.paused) this.pause('Automatic repair');
    if (!this.paused && Math.floor(now/60000) !== Math.floor(Date.parse(prev.at)/60000))
      this.add('diary','Diary entry saved','Frostbyte recorded the latest sample.');
  }
  pause(actor) {
    this.paused = true;
    this.add('repair','Diary paused',actor + ' deferred the diary workload.');
  }
  action(name) {
    if (name === 'heat') {
      if (this.heat || this.paused) return 'A replay is already running.';
      this.heat = 30;
      this.add('system','CPU spike started','Replaying a busy server in the demo habitat.');
      this.advance(this.now);
      return 'CPU spike started.';
    }
    if (name === 'fix') {
      if (this.paused) return 'Diary already paused; watching recovery.';
      if (this.high < 3) return this.high ? 'Checking for three high readings.' : 'No repair needed.';
      this.pause('Manual repair');
      return 'Diary paused.';
    }
    this.auto = name === 'auto-on';
    this.add('system',this.auto ? 'Auto-fix enabled' : 'Auto-fix disabled','Demo repair setting changed.');
    return this.auto ? 'Auto-fix is on.' : 'Auto-fix is off.';
  }
}
