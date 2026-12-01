import { createApp } from 'vue'
import App from './App.vue'
import { router } from './router'
import '@fontsource-variable/noto-sans-sc'
import '@fontsource-variable/lora/wght.css'
import 'element-plus/dist/index.css'
import './styles.css'
import './business.css'
import './governance.css'
import './workflow.css'
import './operations.css'
import './video.css'
import './experience.css'
import './queue.css'
import './account.css'

const app = createApp(App).use(router)
void router.isReady().then(() => app.mount('#app'))
