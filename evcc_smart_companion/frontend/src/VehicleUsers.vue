<script setup lang="ts">
import { computed, ref } from 'vue'
import type { User } from './api'

const props = defineProps<{ users: Record<string, User>; t: (key: string) => string }>()
const linkedIds = defineModel<string[]>({ required: true })
const selectedId = ref('')
const availableUsers = computed(() => Object.entries(props.users).filter(([id]) => !linkedIds.value.includes(id)))

function linkUser() {
  if (!availableUsers.value.some(([id]) => id === selectedId.value)) return
  linkedIds.value = [...linkedIds.value, selectedId.value]
  selectedId.value = ''
}

function unlinkUser(id: string) {
  linkedIds.value = linkedIds.value.filter(linkedId => linkedId !== id)
}
</script>

<template>
  <fieldset class="vehicle-users">
    <legend>{{ t('users') }}</legend>
    <ul v-if="linkedIds.length" class="linked-users" role="list">
      <li v-for="id in new Set(linkedIds)" :key="id">
        <span>{{ users[id]?.name ?? id }}</span>
        <button type="button" :aria-label="t('unlinkUser') + ' · ' + (users[id]?.name ?? id)"
          @click="unlinkUser(id)">{{ t('unlinkUser') }}</button>
      </li>
    </ul>
    <p v-else>{{ Object.keys(users).length ? t('noVehicleUsers') : t('noVehicleUserProfiles') }}</p>
    <form v-if="availableUsers.length" class="toolbar" @submit.prevent="linkUser">
      <select v-model="selectedId" :aria-label="t('addUser')">
        <option value="" disabled>{{ t('chooseUser') }}</option>
        <option v-for="[id, user] in availableUsers" :key="id" :value="id">{{ user.name }}</option>
      </select>
      <button :disabled="!selectedId">{{ t('addUser') }}</button>
    </form>
  </fieldset>
</template>

<style scoped>
.vehicle-users { display: grid; align-content: start; gap: 10px; min-width: 0; }
.vehicle-users legend { font-weight: 650; }
.linked-users { display: grid; list-style: none; margin: 0; padding: 0; }
.linked-users li {
  display: flex; align-items: center; flex-wrap: wrap; justify-content: space-between;
  gap: 8px; padding-block: 6px; border-bottom: 1px solid var(--edge);
}
.linked-users span { overflow-wrap: anywhere; min-width: 0; }
.vehicle-users select { flex: 1 1 10rem; min-width: 0; }
</style>
