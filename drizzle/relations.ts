import { relations } from "drizzle-orm/relations";
import { links, rawMentions, sourceFiles, songs, linkSongs, playlists, playlistTrackCache, songPlaylists, addHistory, bins, suggestionStats, rejectionTags, songRejectionTags, multisongRuns } from "./schema";

export const rawMentionsRelations = relations(rawMentions, ({one}) => ({
	link: one(links, {
		fields: [rawMentions.linkId],
		references: [links.id]
	}),
	sourceFile: one(sourceFiles, {
		fields: [rawMentions.sourceFileId],
		references: [sourceFiles.id]
	}),
}));

export const linksRelations = relations(links, ({many}) => ({
	rawMentions: many(rawMentions),
	linkSongs: many(linkSongs),
	bins: many(bins),
	multisongRuns: many(multisongRuns),
}));

export const sourceFilesRelations = relations(sourceFiles, ({many}) => ({
	rawMentions: many(rawMentions),
}));

export const linkSongsRelations = relations(linkSongs, ({one}) => ({
	song: one(songs, {
		fields: [linkSongs.songId],
		references: [songs.id]
	}),
	link: one(links, {
		fields: [linkSongs.linkId],
		references: [links.id]
	}),
}));

export const songsRelations = relations(songs, ({many}) => ({
	linkSongs: many(linkSongs),
	songPlaylists: many(songPlaylists),
	addHistories: many(addHistory),
	bins: many(bins),
	songRejectionTags: many(songRejectionTags),
}));

export const playlistTrackCacheRelations = relations(playlistTrackCache, ({one}) => ({
	playlist: one(playlists, {
		fields: [playlistTrackCache.playlistId],
		references: [playlists.id]
	}),
}));

export const playlistsRelations = relations(playlists, ({many}) => ({
	playlistTrackCaches: many(playlistTrackCache),
	songPlaylists: many(songPlaylists),
	addHistories: many(addHistory),
	suggestionStats: many(suggestionStats),
}));

export const songPlaylistsRelations = relations(songPlaylists, ({one}) => ({
	playlist: one(playlists, {
		fields: [songPlaylists.playlistId],
		references: [playlists.id]
	}),
	song: one(songs, {
		fields: [songPlaylists.songId],
		references: [songs.id]
	}),
}));

export const addHistoryRelations = relations(addHistory, ({one}) => ({
	playlist: one(playlists, {
		fields: [addHistory.playlistId],
		references: [playlists.id]
	}),
	song: one(songs, {
		fields: [addHistory.songId],
		references: [songs.id]
	}),
}));

export const binsRelations = relations(bins, ({one}) => ({
	song: one(songs, {
		fields: [bins.songId],
		references: [songs.id]
	}),
	link: one(links, {
		fields: [bins.linkId],
		references: [links.id]
	}),
}));

export const suggestionStatsRelations = relations(suggestionStats, ({one}) => ({
	playlist: one(playlists, {
		fields: [suggestionStats.playlistId],
		references: [playlists.id]
	}),
}));

export const songRejectionTagsRelations = relations(songRejectionTags, ({one}) => ({
	rejectionTag: one(rejectionTags, {
		fields: [songRejectionTags.tagId],
		references: [rejectionTags.id]
	}),
	song: one(songs, {
		fields: [songRejectionTags.songId],
		references: [songs.id]
	}),
}));

export const rejectionTagsRelations = relations(rejectionTags, ({many}) => ({
	songRejectionTags: many(songRejectionTags),
}));

export const multisongRunsRelations = relations(multisongRuns, ({one}) => ({
	link: one(links, {
		fields: [multisongRuns.linkId],
		references: [links.id]
	}),
}));