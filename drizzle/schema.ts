import { sqliteTable, AnySQLiteColumn, integer, numeric, real, text, foreignKey, index } from "drizzle-orm/sqlite-core"
  import { sql } from "drizzle-orm"

export const sourceFiles = sqliteTable("source_files", {
	id: integer().primaryKey().notNull(),
	name: text({ length: 255 }).notNull(),
	kind: text({ length: 32 }).notNull(),
	path: text({ length: 1024 }).notNull(),
	lastImportedAt: numeric("last_imported_at"),
});

export const links = sqliteTable("links", {
	id: integer().primaryKey().notNull(),
	kind: text({ length: 32 }).notNull(),
	canonicalUrl: text("canonical_url", { length: 2048 }),
	textKey: text("text_key", { length: 1024 }),
	dedupKey: text("dedup_key", { length: 1024 }).notNull(),
	timesMentioned: integer("times_mentioned").notNull(),
	priorityScore: real("priority_score").notNull(),
	fetchStatus: text("fetch_status", { length: 16 }).notNull(),
	classification: text({ length: 16 }).notNull(),
	metadataJson: text("metadata_json"),
	maxEffortTried: integer("max_effort_tried").notNull(),
	resolutionExhausted: numeric("resolution_exhausted").notNull(),
	userNote: text("user_note"),
	createdAt: numeric("created_at").notNull(),
	snoozedUntilTs: numeric("snoozed_until_ts"),
	snoozedUntilPick: integer("snoozed_until_pick"),
});

export const songs = sqliteTable("songs", {
	id: integer().primaryKey().notNull(),
	title: text({ length: 512 }),
	artist: text({ length: 512 }),
	album: text({ length: 512 }),
	context: text({ length: 512 }),
	ytmusicVideoId: text("ytmusic_video_id", { length: 32 }),
	ytmusicUrl: text("ytmusic_url", { length: 512 }),
	confidence: real().notNull(),
	resolutionMethod: text("resolution_method", { length: 32 }),
	status: text({ length: 16 }).notNull(),
	maxEffortTried: integer("max_effort_tried").notNull(),
	resolutionExhausted: numeric("resolution_exhausted").notNull(),
	mentionCount: integer("mention_count").notNull(),
	userNote: text("user_note"),
	createdAt: numeric("created_at").notNull(),
	role: text({ length: 16 }).default("detected"),
	variantOf: integer("variant_of"),
});

export const playlists = sqliteTable("playlists", {
	id: integer().primaryKey().notNull(),
	ytmusicPlaylistId: text("ytmusic_playlist_id", { length: 64 }).notNull(),
	name: text({ length: 512 }).notNull(),
	isSelected: numeric("is_selected").notNull(),
	trackCacheUpdatedAt: numeric("track_cache_updated_at"),
	totalTracks: integer("total_tracks"),
});

export const llmCache = sqliteTable("llm_cache", {
	id: integer().primaryKey().notNull(),
	inputHash: text("input_hash", { length: 64 }).notNull(),
	taskType: text("task_type", { length: 32 }).notNull(),
	resultJson: text("result_json").notNull(),
	modeUsed: text("mode_used", { length: 16 }).notNull(),
	createdAt: numeric("created_at").notNull(),
	inputJson: text("input_json"),
});

export const settings = sqliteTable("settings", {
	key: text({ length: 64 }).primaryKey().notNull(),
	value: text().notNull(),
});

export const rawMentions = sqliteTable("raw_mentions", {
	id: integer().primaryKey().notNull(),
	sourceFileId: integer("source_file_id").notNull().references(() => sourceFiles.id),
	rawText: text("raw_text").notNull(),
	extractedUrl: text("extracted_url", { length: 2048 }),
	msgTimestamp: text("msg_timestamp", { length: 32 }),
	lineRef: integer("line_ref"),
	contentHash: text("content_hash", { length: 64 }).notNull(),
	linkId: integer("link_id").references(() => links.id),
	createdAt: numeric("created_at").notNull(),
});

export const linkSongs = sqliteTable("link_songs", {
	id: integer().primaryKey().notNull(),
	linkId: integer("link_id").notNull().references(() => links.id),
	songId: integer("song_id").notNull().references(() => songs.id),
});

export const playlistTrackCache = sqliteTable("playlist_track_cache", {
	id: integer().primaryKey().notNull(),
	playlistId: integer("playlist_id").notNull().references(() => playlists.id),
	videoId: text("video_id", { length: 32 }).notNull(),
	title: text({ length: 512 }),
	artist: text({ length: 512 }),
	normKey: text("norm_key", { length: 600 }),
},
(table) => [
	index("ix_ptc_norm_key").on(table.normKey),
]);

export const songPlaylists = sqliteTable("song_playlists", {
	id: integer().primaryKey().notNull(),
	songId: integer("song_id").notNull().references(() => songs.id),
	playlistId: integer("playlist_id").notNull().references(() => playlists.id),
	status: text({ length: 16 }).notNull(),
	confidence: real().notNull(),
	addedAt: numeric("added_at"),
	revertedAt: numeric("reverted_at"),
});

export const addHistory = sqliteTable("add_history", {
	id: integer().primaryKey().notNull(),
	songId: integer("song_id").notNull().references(() => songs.id),
	playlistId: integer("playlist_id").notNull().references(() => playlists.id),
	mode: text({ length: 8 }).notNull(),
	confidence: real().notNull(),
	action: text({ length: 8 }).notNull(),
	timestamp: numeric().notNull(),
});

export const bins = sqliteTable("bins", {
	id: integer().primaryKey().notNull(),
	linkId: integer("link_id").references(() => links.id),
	songId: integer("song_id").references(() => songs.id),
	kind: text({ length: 16 }).notNull(),
	priority: integer().notNull(),
	note: text(),
	status: text({ length: 16 }).notNull(),
	createdAt: numeric("created_at").notNull(),
});

export const suggestionStats = sqliteTable("suggestion_stats", {
	id: integer().primaryKey().notNull(),
	featureType: text("feature_type", { length: 16 }).notNull(),
	featureValue: text("feature_value", { length: 512 }).notNull(),
	playlistId: integer("playlist_id").notNull().references(() => playlists.id),
	addCount: integer("add_count").notNull(),
	rejectCount: integer("reject_count").notNull(),
	source: text({ length: 16 }).notNull(),
	bootstrapCount: integer("bootstrap_count").default(0),
});

export const rejectionTags = sqliteTable("rejection_tags", {
	id: integer().primaryKey().notNull(),
	name: text({ length: 64 }).notNull(),
	description: text(),
	createdAt: numeric("created_at").notNull(),
});

export const songRejectionTags = sqliteTable("song_rejection_tags", {
	id: integer().primaryKey().notNull(),
	songId: integer("song_id").notNull().references(() => songs.id),
	tagId: integer("tag_id").notNull().references(() => rejectionTags.id),
});

export const multisongRuns = sqliteTable("multisong_runs", {
	id: integer().primaryKey().notNull(),
	linkId: integer("link_id").notNull().references(() => links.id),
	status: text({ length: 16 }).notNull(),
	summary: text(),
	traceJson: text("trace_json"),
	resultJson: text("result_json"),
	createdAt: numeric("created_at").notNull(),
	progressJson: text("progress_json"),
});

