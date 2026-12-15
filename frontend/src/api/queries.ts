import { keepPreviousData, type UseQueryOptions } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { useApiQuery } from "./hooks";
import { client, unwrap } from "./http";

/**
 * Shared cache keys and queries for the lists many pages read.
 *
 * Every page that needs "all members" or "all groups" goes through the same key
 * here, so one fetch serves the list page, the dashboard and every picker — and
 * a mutation that invalidates the key refreshes all of them. Keys are prefix
 * matched on invalidation: `queryKeys.members()` also covers each member's
 * detail and inlines (`["members", id, ...]`), `queryKeys.trainings()` covers
 * the per-member training lists.
 */
export const queryKeys = {
  members: () => ["members"],
  youthLeaders: () => ["members", "youth-leaders"],
  member: (id: number) => ["members", id],
  memberRefs: (forList: MemberRefsFor, q: string) => ["members", "refs", forList, q],
  memberEmergencyContacts: (id: number) => ["members", id, "emergency-contacts"],
  memberDocuments: (id: number) => ["members", id, "documents"],
  memberPermissions: (id: number) => ["members", id, "permission-members"],
  groups: () => ["groups"],
  /** Under `groups()`, so that a change to the groups refreshes it too. */
  recipientGroups: () => ["groups", "recipients"],
  excursions: () => ["excursions"],
  trainings: () => ["trainings"],
  memberTrainings: (memberId: number) => ["trainings", { member: memberId }],
  trainingCategories: () => ["training-categories"],
  emailAddresses: () => ["mailer", "email-addresses"],
  /** Every message query: both list windows, each message's detail and attachments. */
  messages: () => ["mailer", "messages"],
  /** The message list since `since` (`YYYY-MM-DD`), or all of it for `null`. */
  messageList: (since: string | null) => ["mailer", "messages", "list", { since }],
};

/**
 * How long a reference list counts as fresh. These lists back pickers and
 * labels on most pages, and every edit made here invalidates them explicitly,
 * so refetching them on each navigation only repeats the same answer. Changes
 * made by someone else show up after this long (or on reload).
 */
const REFERENCE_STALE_TIME = 5 * 60_000;

type ListOptions<T> = Omit<UseQueryOptions<T, Error>, "queryKey" | "queryFn">;

function useReferenceList<T>(key: unknown[], fn: () => Promise<T>, options?: ListOptions<T>) {
  return useApiQuery(key, fn, { staleTime: REFERENCE_STALE_TIME, ...options });
}

const fetchMembers = () => unwrap(client.GET("/api/members/"));
const fetchYouthLeaders = () => unwrap(client.GET("/api/members/youth-leaders/options"));
const fetchGroups = () => unwrap(client.GET("/api/members/groups"));
const fetchRecipientGroups = () => unwrap(client.GET("/api/mailer/recipient-groups"));
const fetchExcursions = () => unwrap(client.GET("/api/members/excursions"));
const fetchTrainingCategories = () => unwrap(client.GET("/api/members/training-categories"));
const fetchEmailAddresses = () => unwrap(client.GET("/api/mailer/email-addresses"));

type Members = Awaited<ReturnType<typeof fetchMembers>>;
type YouthLeaders = Awaited<ReturnType<typeof fetchYouthLeaders>>;
type Groups = Awaited<ReturnType<typeof fetchGroups>>;
type RecipientGroups = Awaited<ReturnType<typeof fetchRecipientGroups>>;
type Excursions = Awaited<ReturnType<typeof fetchExcursions>>;
type TrainingCategories = Awaited<ReturnType<typeof fetchTrainingCategories>>;
type EmailAddresses = Awaited<ReturnType<typeof fetchEmailAddresses>>;

/** Every member the user may list (`GET /api/members/`). */
export function useMembers(options?: ListOptions<Members>) {
  return useReferenceList(queryKeys.members(), fetchMembers, options);
}

/**
 * The members that may be chosen as leaders of a group, excursion or
 * Klettertreff (`GET /api/members/youth-leaders/options`): the youth leader group.
 */
export function useYouthLeaders(options?: ListOptions<YouthLeaders>) {
  return useReferenceList(queryKeys.youthLeaders(), fetchYouthLeaders, options);
}

/** Every group (`GET /api/members/groups`). */
export function useGroups(options?: ListOptions<Groups>) {
  return useReferenceList(queryKeys.groups(), fetchGroups, options);
}

/**
 * The groups a message may be addressed to (`GET /api/mailer/recipient-groups`):
 * those whose members the user may list, the same groups the server accepts.
 */
export function useRecipientGroups(options?: ListOptions<RecipientGroups>) {
  return useReferenceList(queryKeys.recipientGroups(), fetchRecipientGroups, options);
}

/** Every excursion the user may list (`GET /api/members/excursions`). */
export function useExcursions(options?: ListOptions<Excursions>) {
  return useReferenceList(queryKeys.excursions(), fetchExcursions, options);
}

/** Every training category (`GET /api/members/training-categories`). */
export function useTrainingCategories(options?: ListOptions<TrainingCategories>) {
  return useReferenceList(queryKeys.trainingCategories(), fetchTrainingCategories, options);
}

/** Every managed email address (`GET /api/mailer/email-addresses`). */
export function useEmailAddresses(options?: ListOptions<EmailAddresses>) {
  return useReferenceList(queryKeys.emailAddresses(), fetchEmailAddresses, options);
}

/**
 * The list a member search runs for: an excursion's or a note list's
 * participants, or (empty) those of a new excursion. The API gates the search
 * on changing that list, or on creating an excursion.
 */
export type MemberRefsFor = { excursion_id: number } | { notelist_id: number } | Record<string, never>;

/** How long typing must pause before the member search asks the server. */
const MEMBER_SEARCH_DELAY = 200;

/**
 * Confirmed members with every word of `q` in their name (`GET
 * /api/members/refs`): names only, and only the first few. The participant
 * pickers offer every member this way, as the admin's participant inline did,
 * not only those the user may list. While a new search loads, the last
 * answer stays.
 */
export function useMemberRefs(q: string, forList: MemberRefsFor, options?: { enabled?: boolean }) {
  const [query, setQuery] = useState(q.trim());
  useEffect(() => {
    const timer = setTimeout(() => setQuery(q.trim()), MEMBER_SEARCH_DELAY);
    return () => clearTimeout(timer);
  }, [q]);
  return useApiQuery(
    queryKeys.memberRefs(forList, query),
    () => unwrap(client.GET("/api/members/refs", { params: { query: { q: query, ...forList } } })),
    { placeholderData: keepPreviousData, staleTime: REFERENCE_STALE_TIME, ...options },
  );
}
