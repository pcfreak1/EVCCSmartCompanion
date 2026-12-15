<script setup lang="ts">
import type { Group, Routing, User } from './api'
defineProps<{ routing: Routing; users: Record<string, User>; groups: Record<string, Group>; t: (key: string) => string }>()
</script>

<template>
  <div class="field-grid">
    <slot name="users">
      <label>{{ t('users') }}
        <select v-model="routing.users" multiple>
          <option v-for="(user, key) in users" :key="key" :value="key">{{ user.name }}</option>
        </select>
      </label>
    </slot>
    <label>{{ t('groups') }}
      <select v-model="routing.groups" multiple>
        <option v-for="(group, key) in groups" :key="key" :value="key">{{ group.name }}</option>
      </select>
    </label>
  </div>
</template>
