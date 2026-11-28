import { api } from "../api.js";

export const RiskPanel = {
  name: "RiskPanel",
  data() {
    return { alerts: [], scanning: false, lamp: null };
  },
  async mounted() {
    await this.load();
  },
  template: `
  <section>
    <h2>风控尺</h2>
    <div class="sim-bar">
      <button :disabled="scanning" @click="scan">扫描组合风险</button>
      <span v-if="lamp" class="num" :class="{ 'alert-warn': lamp.灯色==='红' }">
        风控灯：{{ lamp.灯色 }} · 有效拦截 {{ lamp.有效拦截数 }} · {{ lamp.aligned ? '灯实一致' : '读写分裂' }}
      </span>
    </div>
    <table class="data-table" style="margin-top:0.75rem">
      <thead><tr><th>级别</th><th>类别</th><th>摘要</th><th>时间</th><th></th></tr></thead>
      <tbody>
        <tr v-for="a in alerts" :key="a.id">
          <td :class="{ 'alert-warn': a.级别==='拦截' }">{{ a.级别 }}</td>
          <td>{{ a.类别 }}</td>
          <td>{{ a.摘要 }}</td>
          <td>{{ a.产生时间 }}</td>
          <td><button @click="dismiss(a.id)">处置</button></td>
        </tr>
      </tbody>
    </table>
  </section>
  `,
  methods: {
    async load() {
      const data = await api.alerts();
      this.alerts = data.items || [];
      const blocks = await api.riskBlocks();
      this.lamp = blocks.lamp || null;
    },
    async dismiss(id) {
      await api.dismissAlert(id);
      await this.load();
    },
    async scan() {
      this.scanning = true;
      try {
        await api.riskScan();
        await this.load();
      } finally {
        this.scanning = false;
      }
    },
  },
};
