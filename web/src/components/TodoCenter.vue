<script setup>
defineProps({ todos: { type: Array, default: () => [] } });
</script>

<template>
  <section class="card">
    <h2>待办中心</h2>
    <p v-if="todos.length === 0" class="muted">暂无待办（空态）</p>
    <ul v-else class="list">
      <li v-for="todo in todos" :key="todo.id || todo.title">
        <span class="tag">{{ todo.platform || "内部" }}</span>
        <span>{{ todo.title }}</span>
        <span class="muted">{{ todo.summary || "" }}</span>
        <span class="tag">{{ todo.status || "待处理" }}</span>
      </li>
    </ul>
    <p class="muted">待办结果以服务端为准，前端不自行判定完成。</p>
  </section>
</template>
