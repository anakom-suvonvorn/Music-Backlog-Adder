-- Current sql file was generated after introspecting the database
-- If you want to run this migration please uncomment this code before executing migrations
/*
CREATE TABLE `source_files` (
	`id` integer PRIMARY KEY NOT NULL,
	`name` text(255) NOT NULL,
	`kind` text(32) NOT NULL,
	`path` text(1024) NOT NULL,
	`last_imported_at` numeric
);
--> statement-breakpoint
CREATE TABLE `links` (
	`id` integer PRIMARY KEY NOT NULL,
	`kind` text(32) NOT NULL,
	`canonical_url` text(2048),
	`text_key` text(1024),
	`dedup_key` text(1024) NOT NULL,
	`times_mentioned` integer NOT NULL,
	`priority_score` real NOT NULL,
	`fetch_status` text(16) NOT NULL,
	`classification` text(16) NOT NULL,
	`metadata_json` text,
	`max_effort_tried` integer NOT NULL,
	`resolution_exhausted` numeric NOT NULL,
	`user_note` text,
	`created_at` numeric NOT NULL,
	`snoozed_until_ts` numeric,
	`snoozed_until_pick` integer
);
--> statement-breakpoint
CREATE TABLE `songs` (
	`id` integer PRIMARY KEY NOT NULL,
	`title` text(512),
	`artist` text(512),
	`album` text(512),
	`context` text(512),
	`ytmusic_video_id` text(32),
	`ytmusic_url` text(512),
	`confidence` real NOT NULL,
	`resolution_method` text(32),
	`status` text(16) NOT NULL,
	`max_effort_tried` integer NOT NULL,
	`resolution_exhausted` numeric NOT NULL,
	`mention_count` integer NOT NULL,
	`user_note` text,
	`created_at` numeric NOT NULL,
	`role` text(16) DEFAULT 'detected',
	`variant_of` integer
);
--> statement-breakpoint
CREATE TABLE `playlists` (
	`id` integer PRIMARY KEY NOT NULL,
	`ytmusic_playlist_id` text(64) NOT NULL,
	`name` text(512) NOT NULL,
	`is_selected` numeric NOT NULL,
	`track_cache_updated_at` numeric,
	`total_tracks` integer
);
--> statement-breakpoint
CREATE TABLE `llm_cache` (
	`id` integer PRIMARY KEY NOT NULL,
	`input_hash` text(64) NOT NULL,
	`task_type` text(32) NOT NULL,
	`result_json` text NOT NULL,
	`mode_used` text(16) NOT NULL,
	`created_at` numeric NOT NULL,
	`input_json` text
);
--> statement-breakpoint
CREATE TABLE `settings` (
	`key` text(64) PRIMARY KEY NOT NULL,
	`value` text NOT NULL
);
--> statement-breakpoint
CREATE TABLE `raw_mentions` (
	`id` integer PRIMARY KEY NOT NULL,
	`source_file_id` integer NOT NULL,
	`raw_text` text NOT NULL,
	`extracted_url` text(2048),
	`msg_timestamp` text(32),
	`line_ref` integer,
	`content_hash` text(64) NOT NULL,
	`link_id` integer,
	`created_at` numeric NOT NULL,
	FOREIGN KEY (`link_id`) REFERENCES `links`(`id`) ON UPDATE no action ON DELETE no action,
	FOREIGN KEY (`source_file_id`) REFERENCES `source_files`(`id`) ON UPDATE no action ON DELETE no action
);
--> statement-breakpoint
CREATE TABLE `link_songs` (
	`id` integer PRIMARY KEY NOT NULL,
	`link_id` integer NOT NULL,
	`song_id` integer NOT NULL,
	FOREIGN KEY (`song_id`) REFERENCES `songs`(`id`) ON UPDATE no action ON DELETE no action,
	FOREIGN KEY (`link_id`) REFERENCES `links`(`id`) ON UPDATE no action ON DELETE no action
);
--> statement-breakpoint
CREATE TABLE `playlist_track_cache` (
	`id` integer PRIMARY KEY NOT NULL,
	`playlist_id` integer NOT NULL,
	`video_id` text(32) NOT NULL,
	`title` text(512),
	`artist` text(512),
	`norm_key` text(600),
	FOREIGN KEY (`playlist_id`) REFERENCES `playlists`(`id`) ON UPDATE no action ON DELETE no action
);
--> statement-breakpoint
CREATE INDEX `ix_ptc_norm_key` ON `playlist_track_cache` (`norm_key`);--> statement-breakpoint
CREATE TABLE `song_playlists` (
	`id` integer PRIMARY KEY NOT NULL,
	`song_id` integer NOT NULL,
	`playlist_id` integer NOT NULL,
	`status` text(16) NOT NULL,
	`confidence` real NOT NULL,
	`added_at` numeric,
	`reverted_at` numeric,
	FOREIGN KEY (`playlist_id`) REFERENCES `playlists`(`id`) ON UPDATE no action ON DELETE no action,
	FOREIGN KEY (`song_id`) REFERENCES `songs`(`id`) ON UPDATE no action ON DELETE no action
);
--> statement-breakpoint
CREATE TABLE `add_history` (
	`id` integer PRIMARY KEY NOT NULL,
	`song_id` integer NOT NULL,
	`playlist_id` integer NOT NULL,
	`mode` text(8) NOT NULL,
	`confidence` real NOT NULL,
	`action` text(8) NOT NULL,
	`timestamp` numeric NOT NULL,
	FOREIGN KEY (`playlist_id`) REFERENCES `playlists`(`id`) ON UPDATE no action ON DELETE no action,
	FOREIGN KEY (`song_id`) REFERENCES `songs`(`id`) ON UPDATE no action ON DELETE no action
);
--> statement-breakpoint
CREATE TABLE `bins` (
	`id` integer PRIMARY KEY NOT NULL,
	`link_id` integer,
	`song_id` integer,
	`kind` text(16) NOT NULL,
	`priority` integer NOT NULL,
	`note` text,
	`status` text(16) NOT NULL,
	`created_at` numeric NOT NULL,
	FOREIGN KEY (`song_id`) REFERENCES `songs`(`id`) ON UPDATE no action ON DELETE no action,
	FOREIGN KEY (`link_id`) REFERENCES `links`(`id`) ON UPDATE no action ON DELETE no action
);
--> statement-breakpoint
CREATE TABLE `suggestion_stats` (
	`id` integer PRIMARY KEY NOT NULL,
	`feature_type` text(16) NOT NULL,
	`feature_value` text(512) NOT NULL,
	`playlist_id` integer NOT NULL,
	`add_count` integer NOT NULL,
	`reject_count` integer NOT NULL,
	`source` text(16) NOT NULL,
	`bootstrap_count` integer DEFAULT 0,
	FOREIGN KEY (`playlist_id`) REFERENCES `playlists`(`id`) ON UPDATE no action ON DELETE no action
);
--> statement-breakpoint
CREATE TABLE `rejection_tags` (
	`id` integer PRIMARY KEY NOT NULL,
	`name` text(64) NOT NULL,
	`description` text,
	`created_at` numeric NOT NULL
);
--> statement-breakpoint
CREATE TABLE `song_rejection_tags` (
	`id` integer PRIMARY KEY NOT NULL,
	`song_id` integer NOT NULL,
	`tag_id` integer NOT NULL,
	FOREIGN KEY (`tag_id`) REFERENCES `rejection_tags`(`id`) ON UPDATE no action ON DELETE no action,
	FOREIGN KEY (`song_id`) REFERENCES `songs`(`id`) ON UPDATE no action ON DELETE no action
);
--> statement-breakpoint
CREATE TABLE `multisong_runs` (
	`id` integer PRIMARY KEY NOT NULL,
	`link_id` integer NOT NULL,
	`status` text(16) NOT NULL,
	`summary` text,
	`trace_json` text,
	`result_json` text,
	`created_at` numeric NOT NULL,
	`progress_json` text,
	FOREIGN KEY (`link_id`) REFERENCES `links`(`id`) ON UPDATE no action ON DELETE no action
);

*/