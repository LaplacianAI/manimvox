// SPDX-License-Identifier: GPL-3.0-or-later
// Copyright (C) 2026 LaplacianAI
//
// A Flamenco 3 job type that renders the frames of a manimvox shot with manimvox's Blender bridge. Copy this file
// into the folder named "scripts" next to the flamenco-manager program (create it if there is none); the Manager
// reads it the next time a job is submitted, as the job type "manimvox-shot". `manimvox shots render --where
// flamenco` stages the bridge, the job and the project's files on the farm's shared storage and submits the job;
// each task runs Blender on a few frames: blender -b -y --factory-startup --python bridge.py -- job.json --frames 1-10.
//
// Like Flamenco's own job types, it is licensed under the GNU GPL version 3 or later (see LICENSE in this folder).
// This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY; without even the implied
// warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU General Public License for details.

const JOB_TYPE = {
  label: "manimvox shot",
  description: "Frames of a manimvox shot, rendered by its Blender bridge (manimvox shots render --where flamenco)",
  settings: [
    { key: "bridge", type: "string", required: true, visible: "submission",
      description: "The manimvox Blender bridge (bridge.py) on the shared storage, as the workers see it" },
    { key: "job", type: "string", required: true, visible: "submission",
      description: "The shot's job (job.json) on the shared storage, as the workers see it" },
    { key: "chunks", type: "string", required: true, visible: "submission",
      description: "The frames, one task per range, separated by ';', such as 1-10;11-20;25" },
  ],
};

function frameCount(chunk) {
  var count = 0;
  var parts = chunk.split(",");
  for (var i = 0; i < parts.length; i++) {
    var ends = parts[i].split("-");
    count += ends.length > 1 ? parseInt(ends[1], 10) - parseInt(ends[0], 10) + 1 : 1;
  }
  return count;
}

function compileJob(job) {
  var settings = job.settings;
  var chunks = settings.chunks.split(";");
  for (var i = 0; i < chunks.length; i++) {
    var chunk = chunks[i].trim();
    if (chunk === "") {
      continue;
    }
    var task = author.Task("frames " + chunk, "blender");
    task.addCommand(author.Command("blender-render", {
      exe: "{blender}",
      exeArgs: "{blenderArgs}",
      argsBefore: [],
      blendfile: "", // left out of the command when empty (Flamenco 3.5 and later): the bridge builds the scene
      args: ["--factory-startup", "--python-exit-code", "1", "--python", settings.bridge, "--", settings.job,
             "--frames", chunk],
    }, frameCount(chunk)));
    job.addTask(task);
  }
}
