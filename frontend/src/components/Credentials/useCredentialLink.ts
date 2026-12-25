import { onMounted, watch } from "vue";
import { useRoute, useRouter } from "vue-router";

/**
 * Follows `?credential=<id>`, which Ctrl+K uses to open one credential. The id leaves the
 * address before the credential opens, so closing it, Back and a reload do not open it again.
 */
export function useCredentialLink(openCredential: (id: string) => Promise<void>): void {
  const route = useRoute();
  const router = useRouter();

  async function follow(): Promise<void> {
    const id = route.query.credential;
    if (typeof id !== "string" || !id) return;
    const query = { ...route.query };
    delete query.credential;
    await router.replace({ query });
    await openCredential(id);
  }

  onMounted(follow);
  watch(() => route.query.credential, follow);
}
