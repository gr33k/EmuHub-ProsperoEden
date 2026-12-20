"""Adapt the pinned Eden Vulkan platform boundary and required renderer fixes."""
from pathlib import Path
import struct
import subprocess
import sys
source, output = map(Path, sys.argv[1:])
port = Path(__file__).resolve().parents[1] / 'headless'
def adapt(relative, destination, replacements):
    text = (source / relative).read_text()
    for old, new in replacements:
        if text.count(old) != 1:
            raise RuntimeError(f"Pinned Vulkan anchor changed: {relative}: {old[:60]}")
        text = text.replace(old, new)
    path = output / destination
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists() or path.read_text() != text:
        path.write_text(text)

adapt('src/core/frontend/emu_window.h', 'include/core/frontend/emu_window.h',
      [('    Xcb,', '    Xcb,\n    PS5,')])
adapt('src/video_core/renderer_vulkan/vk_rasterizer.cpp', 'vulkan_rasterizer.cpp', [
    # Compute synchronization (dev_vulkan.h compute_barriers): indirect
    # dispatches returned before the pre-dispatch barrier, and no barrier made a dispatch's
    # writes visible to later indirect arguments, vertex/index fetch, shaders or copies.
    ('void RasterizerVulkan::DispatchCompute() {',
     """namespace {
constexpr VkMemoryBarrier COMPUTE_WRITE_BARRIER{
    .sType = VK_STRUCTURE_TYPE_MEMORY_BARRIER,
    .pNext = nullptr,
    .srcAccessMask = VK_ACCESS_SHADER_WRITE_BIT,
    .dstAccessMask = VK_ACCESS_INDIRECT_COMMAND_READ_BIT | VK_ACCESS_INDEX_READ_BIT |
                     VK_ACCESS_VERTEX_ATTRIBUTE_READ_BIT | VK_ACCESS_UNIFORM_READ_BIT |
                     VK_ACCESS_SHADER_READ_BIT | VK_ACCESS_SHADER_WRITE_BIT |
                     VK_ACCESS_TRANSFER_READ_BIT | VK_ACCESS_TRANSFER_WRITE_BIT,
};
constexpr VkMemoryBarrier COMPUTE_INPUT_BARRIER{
    .sType = VK_STRUCTURE_TYPE_MEMORY_BARRIER,
    .pNext = nullptr,
    .srcAccessMask = VK_ACCESS_MEMORY_WRITE_BIT,
    .dstAccessMask = VK_ACCESS_MEMORY_READ_BIT | VK_ACCESS_INDIRECT_COMMAND_READ_BIT,
};
constexpr VkPipelineStageFlags COMPUTE_CONSUMER_STAGES =
    VK_PIPELINE_STAGE_DRAW_INDIRECT_BIT | VK_PIPELINE_STAGE_VERTEX_INPUT_BIT |
    VK_PIPELINE_STAGE_ALL_GRAPHICS_BIT | VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT |
    VK_PIPELINE_STAGE_TRANSFER_BIT;
} // namespace

void RasterizerVulkan::DispatchCompute() {"""),
    ('        scheduler.RequestOutsideRenderPassOperationContext();\n        scheduler.Record([pipeline, indirect_buffer = buffer->Handle(),',
     """        scheduler.RequestOutsideRenderPassOperationContext();
        if (::Eden::DevVulkan::compute_barriers) {
            scheduler.Record([](vk::CommandBuffer cmdbuf) {
                cmdbuf.PipelineBarrier(vk::PIPELINE_STAGE_GRAPHICS_COMPUTE_TRANSFER,
                                       VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT | VK_PIPELINE_STAGE_DRAW_INDIRECT_BIT,
                                       0, COMPUTE_INPUT_BARRIER);
            });
        }
        scheduler.Record([pipeline, indirect_buffer = buffer->Handle(),"""),
    ('            cmdbuf.DispatchIndirect(indirect_buffer, indirect_offset);\n',
     """            cmdbuf.DispatchIndirect(indirect_buffer, indirect_offset);
            if (::Eden::DevVulkan::compute_barriers)
                cmdbuf.PipelineBarrier(VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, COMPUTE_CONSUMER_STAGES, 0,
                                       COMPUTE_WRITE_BARRIER);
"""),
    ('        cmdbuf.Dispatch(dim[0], dim[1], dim[2]);\n',
     """        cmdbuf.Dispatch(dim[0], dim[1], dim[2]);
        if (::Eden::DevVulkan::compute_barriers)
            cmdbuf.PipelineBarrier(VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, COMPUTE_CONSUMER_STAGES, 0,
                                   COMPUTE_WRITE_BARRIER);
"""),
    # CounterEnable below starts a query immediately. A deferred clear has no
    # active pass yet, so later realization would end that query in a different
    # render-pass scope (VUID-vkCmdEndQuery-None-07007). Keep the immediate path
    # when the guest enables occlusion counting.
    ('const bool can_defer_clear = ENABLE_DEFERRED_CLEAR &&',
     'const bool can_defer_clear = ENABLE_DEFERRED_CLEAR && !regs.zpass_pixel_count_enable &&'),
    ('#include <algorithm>', '#include <algorithm>\n#include "performance.h"'),
    # Guest threads take the cache locks here (tracked-page writes, flush-area reads).
    ('bool RasterizerVulkan::OnCPUWrite(DAddr addr, u64 size) {',
     'bool RasterizerVulkan::OnCPUWrite(DAddr addr, u64 size) {\n    ::Eden::Performance::Timer guest_write_timer(::Eden::Performance::guest_cpu_write);'),
    ('VideoCore::RasterizerDownloadArea RasterizerVulkan::GetFlushArea(DAddr addr, u64 size) {',
     'VideoCore::RasterizerDownloadArea RasterizerVulkan::GetFlushArea(DAddr addr, u64 size) {\n    ::Eden::Performance::Timer guest_read_timer(::Eden::Performance::guest_cpu_read);\n'
     # A read of memory no image was ever registered in: the texture cache would find none and
     # change nothing, so its lock (held by the GPU thread through every draw) is not taken
     # (headless/image_pages.h).
     '    if (::Eden::ImagePages::NeverHeld(addr, size)) {\n'
     '        return VideoCore::RasterizerDownloadArea{\n'
     '            .start_address = Common::AlignDown(addr, Core::DEVICE_PAGESIZE),\n'
     '            .end_address = Common::AlignUp(addr + size, Core::DEVICE_PAGESIZE),\n'
     '            .preemtive = true,\n'
     '        };\n'
     '    }'),
    # ... and wait for those locks spinning briefly before sleeping (performance.h GuestCacheLock).
    ('        std::scoped_lock lock{texture_cache.mutex};\n        auto area = texture_cache.GetFlushArea(addr, size);',
     '        ::Eden::Performance::GuestCacheLock(texture_cache.mutex);\n'
     '        std::lock_guard lock{texture_cache.mutex, std::adopt_lock};\n        auto area = texture_cache.GetFlushArea(addr, size);'),
    ('        std::scoped_lock lock{buffer_cache.mutex};\n        if (buffer_cache.OnCPUWrite(addr, size)) {',
     '        ::Eden::Performance::GuestCacheLock(buffer_cache.mutex);\n'
     '        std::lock_guard lock{buffer_cache.mutex, std::adopt_lock};\n        if (buffer_cache.OnCPUWrite(addr, size)) {'),
    ('        std::scoped_lock lock{texture_cache.mutex};\n        texture_cache.WriteMemory(addr, size);\n    }\n    pipeline_cache.InvalidateRegion(addr, size);',
     '        ::Eden::Performance::GuestCacheLock(texture_cache.mutex);\n'
     '        std::lock_guard lock{texture_cache.mutex, std::adopt_lock};\n        texture_cache.WriteMemory(addr, size);\n    }\n    pipeline_cache.InvalidateRegion(addr, size);'),
    # The upstream code has an __ANDROID__ ifdef for DRAWS_TO_DISPATCH (512 vs 4096) and
    # CHECK_MASK (3 vs 7). Neither branch applies: replace the whole block. 512 draws per
    # command buffer submission: 4,096 exceeds the PS5 GPU watchdog timeout in shader-heavy
    # scenes (VK_ERROR_DEVICE_LOST in one game's cities). CHECK_MASK is the configurable
    # dispatch interval (dev-settings dispatch_draws=N); default 64 draws between hand-offs.
    ('#ifdef __ANDROID__\n    static constexpr u32 DRAWS_TO_DISPATCH = 512;\n    static constexpr u32 CHECK_MASK = 3;\n#else\n    static constexpr u32 DRAWS_TO_DISPATCH = 4096;\n    static constexpr u32 CHECK_MASK = 7;\n#endif // __ANDROID__\n\n    static_assert(DRAWS_TO_DISPATCH % (CHECK_MASK + 1) == 0);\n',
     '    static constexpr u32 DRAWS_TO_DISPATCH = 512;\n    const u32 CHECK_MASK = ::Eden::Performance::dispatch_mask.load(std::memory_order_relaxed);\n    recorded_tick = scheduler.CurrentTick();\n\n'),
    # A guest fence with something to wait for submits twice in a row: its own Flush
    # (InnerFence::Queue, vk_fence_manager.cpp), then the fence manager's FlushCommands, which
    # asks only whether a draw was counted since the counter was last cleared - and a fence's
    # Flush does not clear it. The second submission holds nothing: a quarter of a millisecond
    # of the worker thread in the driver, and a large open-world game makes seven of them a
    # frame (24 submissions a frame, 7 of them empty). FlushCommands now submits only when
    # nothing has been submitted since the last draw was recorded (FlushWork notes the
    # scheduler's tick at every draw, clear and dispatch).
    ('void RasterizerVulkan::FlushCommands() {\n    if (draw_counter == 0) {\n        return;\n    }\n    draw_counter = 0;\n    scheduler.Flush();\n}',
     'namespace {\n// The scheduler\'s tick when the last draw, clear or dispatch was recorded (GPU thread).\nu64 recorded_tick = 0;\n} // namespace\n\nvoid RasterizerVulkan::FlushCommands() {\n    if (draw_counter == 0) {\n        return;\n    }\n    draw_counter = 0;\n    if (scheduler.CurrentTick() != recorded_tick) {\n        return; // a submission has taken every draw already\n    }\n    scheduler.Flush();\n}'),
    # Where the ~4 us a draw spends goes: six phases under one running clock, each Mark taking the
    # gap since the previous one so they do not overlap. The Timer still wraps the whole function,
    # so a draw that returns early is charged for its unmarked tail and the sum of the six falls
    # short by that amount plus two clock reads per phase. control/scheduler.cpp aside, this is the
    # only place the dispatch's time can be spent - so its six numbers should add up to it.
    ('''    FlushWork();
    gpu_memory->FlushCaching();

    GraphicsPipeline* const pipeline{pipeline_cache.CurrentGraphicsPipeline()};
    if (!pipeline) {
        return;
    }
    std::scoped_lock lock{buffer_cache.mutex, texture_cache.mutex};
    // update engine as channel may be different.
    pipeline->SetEngine(maxwell3d, gpu_memory);
    if (!pipeline->Configure(is_indexed))
        return;

    UpdateDynamicStates();

    query_cache.NotifySegment(true);
    HandleTransformFeedback();
    query_cache.CounterEnable(VideoCommon::QueryType::ZPassPixelCount64, maxwell3d->regs.zpass_pixel_count_enable);
    draw_func();''',
     '''    const ::Eden::Performance::Timer rasterizer_draw_timer(::Eden::Performance::rasterizer_draw);
    auto phase = ::Eden::Performance::MarkStart();
    FlushWork();
    gpu_memory->FlushCaching();
    ::Eden::Performance::Mark(::Eden::Performance::draw_flush, phase);

    GraphicsPipeline* const pipeline{pipeline_cache.CurrentGraphicsPipeline()};
    ::Eden::Performance::Mark(::Eden::Performance::draw_pipeline, phase);
    if (!pipeline) {
        return;
    }
    std::scoped_lock lock{buffer_cache.mutex, texture_cache.mutex};
    // update engine as channel may be different.
    pipeline->SetEngine(maxwell3d, gpu_memory);
    // Waiting for both cache mutexes. SetEngine between them and here is two pointer assignments,
    // and the hold itself carries on through what follows: the phases below measure it.
    ::Eden::Performance::Mark(::Eden::Performance::draw_lock_wait, phase);
    if (!pipeline->Configure(is_indexed))
        return;
    ::Eden::Performance::Mark(::Eden::Performance::draw_config, phase);

    UpdateDynamicStates();

    query_cache.NotifySegment(true);
    HandleTransformFeedback();
    query_cache.CounterEnable(VideoCommon::QueryType::ZPassPixelCount64, maxwell3d->regs.zpass_pixel_count_enable);
    ::Eden::Performance::Mark(::Eden::Performance::draw_state, phase);
    draw_func();
    ::Eden::Performance::Mark(::Eden::Performance::draw_record, phase);'''),
    # Development: where OnCPUWrite spends its time (performance.h CpuWriteDetail).
    ("""    DEBUG_ASSERT(addr != 0 || size != 0);
    {
        ::Eden::Performance::GuestCacheLock(buffer_cache.mutex);
        std::lock_guard lock{buffer_cache.mutex, std::adopt_lock};
        if (buffer_cache.OnCPUWrite(addr, size)) {
            return true;
        }
    }
    {
        ::Eden::Performance::GuestCacheLock(texture_cache.mutex);
        std::lock_guard lock{texture_cache.mutex, std::adopt_lock};
        texture_cache.WriteMemory(addr, size);
    }
    pipeline_cache.InvalidateRegion(addr, size);
    return false;
""",
     """    DEBUG_ASSERT(addr != 0 || size != 0);
    // A write to the page this core's last queued write covers joins it (performance.h DeferWrite).
    if (::Eden::Performance::cpu_write_defer.load(std::memory_order_relaxed) &&
        ::Eden::Performance::ExtendDeferredWrite(addr, size, ::Eden::Performance::cpu_write_core)) {
        return false;
    }
    // Under the buffer cache lock: mark the buffer pages after this write CPU-modified as their own
    // first writes would (performance.h cpu_write_ahead), up to a page no buffer covers or one the
    // GPU modified.
    const auto write_ahead = [this](DAddr written, u64 written_size) {
        const unsigned pages = ::Eden::Performance::cpu_write_ahead.load(std::memory_order_relaxed);
        unsigned marked = 0;
        DAddr page = Common::AlignDown(written + written_size - 1, Core::DEVICE_PAGESIZE) + Core::DEVICE_PAGESIZE;
        for (; marked < pages; ++marked, page += Core::DEVICE_PAGESIZE)
            if (!buffer_cache.IsRegionRegistered(page, Core::DEVICE_PAGESIZE) ||
                buffer_cache.OnCPUWrite(page, Core::DEVICE_PAGESIZE))
                break;
        return marked;
    };
    if (::Eden::Performance::cpu_write_detail.load(std::memory_order_relaxed)) [[unlikely]] {
        using Detail = ::Eden::Performance::CpuWriteDetail;
        Detail& stats = ::Eden::Performance::cpu_write_stats[::Eden::Performance::cpu_write_core & 3];
        long long mark = ::Eden::Performance::NowNs();
        const auto lap = [&](std::atomic<unsigned long long> Detail::*total) {
            const long long now = ::Eden::Performance::NowNs();
            (stats.*total).fetch_add(static_cast<unsigned long long>(now - mark), std::memory_order_relaxed);
            mark = now;
        };
        {
            ::Eden::Performance::GuestCacheLock(buffer_cache.mutex);
            std::lock_guard lock{buffer_cache.mutex, std::adopt_lock};
            lap(&Detail::buffer_wait_ns);
            const bool registered = buffer_cache.IsRegionRegistered(addr, size);
            const bool gpu_modified = buffer_cache.OnCPUWrite(addr, size);
            lap(&Detail::buffer_ns);
            (!registered ? stats.unregistered : gpu_modified ? stats.gpu_modified : stats.cpu_modified)
                .fetch_add(1, std::memory_order_relaxed);
            if (gpu_modified) {
                return true;
            }
            if (registered)
                stats.ahead_pages.fetch_add(write_ahead(addr, size), std::memory_order_relaxed);
            lap(&Detail::buffer_ns);
        }
        {
            ::Eden::Performance::GuestCacheLock(texture_cache.mutex);
            std::lock_guard lock{texture_cache.mutex, std::adopt_lock};
            lap(&Detail::texture_wait_ns);
            texture_cache.WriteMemory(addr, size);
            lap(&Detail::texture_ns);
        }
        pipeline_cache.InvalidateRegion(addr, size);
        lap(&Detail::shader_ns);
        return false;
    }
    {
        ::Eden::Performance::GuestCacheLock(buffer_cache.mutex);
        std::lock_guard lock{buffer_cache.mutex, std::adopt_lock};
        if (buffer_cache.OnCPUWrite(addr, size)) {
            return true;
        }
        write_ahead(addr, size);
    }
    {
        ::Eden::Performance::GuestCacheLock(texture_cache.mutex);
        std::lock_guard lock{texture_cache.mutex, std::adopt_lock};
        texture_cache.WriteMemory(addr, size);
    }
    pipeline_cache.InvalidateRegion(addr, size);
    return false;
"""),
    # A forced release blocks the GPU thread until the fence thread has retired
    # every older fence. Time only that producer-side drain.
    ('    fence_manager.WaitPendingFences(force);',
     '''    if (force) {
        ::Eden::Performance::Timer drain_timer(::Eden::Performance::gpu_fence_drain, 0, true);
        fence_manager.WaitPendingFences(force);
    } else {
        fence_manager.WaitPendingFences(force);
    }'''),
    # UpdateDynamicStates asked the cache for the current pipeline a second time
    # per draw, recomputing the same fixed-state key. Reuse PrepareDraw's result;
    # other callers keep the original lookup.
    ('template <typename Func>\nvoid RasterizerVulkan::PrepareDraw(bool is_indexed, Func&& draw_func) {',
     '''namespace {
// GPU thread only: the pipeline PrepareDraw refreshed for the draw in progress.
GraphicsPipeline* prepared_pipeline = nullptr;
} // namespace

template <typename Func>
void RasterizerVulkan::PrepareDraw(bool is_indexed, Func&& draw_func) {'''),
    ('    std::scoped_lock lock{buffer_cache.mutex, texture_cache.mutex};\n    // update engine as channel may be different.',
     '''    ::Eden::Performance::YieldToGuests();  // a guest thread asleep on a cache lock goes first
    ::Eden::AstcPolicy::Draw();
    std::scoped_lock lock{buffer_cache.mutex, texture_cache.mutex};
    prepared_pipeline = pipeline;
    SCOPE_EXIT {
        prepared_pipeline = nullptr;
    };
    // update engine as channel may be different.'''),
    ('        if (auto* gp = pipeline_cache.CurrentGraphicsPipeline(); gp && gp->HasDynamicVertexInput()) {',
     '        if (auto* gp = prepared_pipeline ? prepared_pipeline : pipeline_cache.CurrentGraphicsPipeline();\n            gp && gp->HasDynamicVertexInput()) {'),
    # Development GPU fault probe (dev_vulkan.h, pipeline_trace=on): once the runner
    # creates /app0/sync-draws.txt, report every draw/dispatch to klog and wait for the
    # GPU, so the last report before a fatal GPU fault names the operation.
    ('#include "performance.h"', '#include "performance.h"\n#include "dev_vulkan.h"\n#include "diagnostics.h"\n#include "image_pages.h"\n#include "astc_policy.h"\n#include <filesystem>'),
    ('GraphicsPipeline* prepared_pipeline = nullptr;',
     'GraphicsPipeline* prepared_pipeline = nullptr;\n'
     '// The pipeline of the last prepared draw, for the development fault probe.\n'
     'GraphicsPipeline* probe_pipeline = nullptr;\n'
     'bool SyncProbeActive() {\n'
     '    static unsigned poll = 0;\n'
     '    static bool active = false;\n'
     '    if (!active && ::Eden::DevVulkan::trace_pipelines && (++poll & 255) == 0)\n'
     '        active = std::filesystem::exists("/app0/sync-draws.txt");\n'
     '    return active;\n'
     '}\n'
     'void SyncProbe(Scheduler& scheduler, const char* kind, const void* pipeline) {\n'
     '    if (!SyncProbeActive()) return;\n'
     '    static unsigned long long sequence = 0;\n'
     '    char text[96];\n'
     '    std::snprintf(text, sizeof(text), "%s #%llu p=%p", kind, ++sequence, pipeline);\n'
     '    ::Eden::Report("sync", text);\n'
     '    scheduler.Finish();\n'
     '}'),
    ('    prepared_pipeline = pipeline;\n', '    prepared_pipeline = pipeline;\n    probe_pipeline = pipeline;\n'),
    # Development: how long draw preparation holds the cache locks guest writes wait for.
    ('    probe_pipeline = pipeline;\n',
     '    probe_pipeline = pipeline;\n'
     '    const long long hold_start = ::Eden::Performance::cpu_write_detail.load(std::memory_order_relaxed)\n'
     '        ? ::Eden::Performance::NowNs() : 0;\n'
     '    SCOPE_EXIT {\n'
     '        if (hold_start != 0) ::Eden::Performance::AddSince(::Eden::Performance::draw_cache_hold, hold_start);\n'
     '    };\n'),
    ('        }\n    });\n}\n\nvoid RasterizerVulkan::DrawIndirect() {',
     '        }\n    });\n    SyncProbe(scheduler, "draw", probe_pipeline);\n}\n\nvoid RasterizerVulkan::DrawIndirect() {'),
    ('void RasterizerVulkan::DrawTexture() {', 'void RasterizerVulkan::DrawTexture() {\n    SCOPE_EXIT { SyncProbe(scheduler, "draw_texture", nullptr); };'),
    ('void RasterizerVulkan::Clear(u32 layer_count) {', 'void RasterizerVulkan::Clear(u32 layer_count) {\n    SCOPE_EXIT { SyncProbe(scheduler, "clear", nullptr); };'),
    ('    ComputePipeline* const pipeline{pipeline_cache.CurrentComputePipeline()};\n    if (!pipeline) {\n        return;\n    }',
     '    ComputePipeline* const pipeline{pipeline_cache.CurrentComputePipeline()};\n    if (!pipeline) {\n        return;\n    }\n'
     '    SCOPE_EXIT { SyncProbe(scheduler, "dispatch", pipeline); };'),
    # Guest writes while the GPU thread holds a cache lock are queued instead of waiting
    # (performance.h cpu_write_defer); the GPU thread runs them before its next draw.
    ('''    {
        ::Eden::Performance::GuestCacheLock(buffer_cache.mutex);
        std::lock_guard lock{buffer_cache.mutex, std::adopt_lock};
        if (buffer_cache.OnCPUWrite(addr, size)) {
            return true;
        }
        write_ahead(addr, size);
    }
    {
        ::Eden::Performance::GuestCacheLock(texture_cache.mutex);
        std::lock_guard lock{texture_cache.mutex, std::adopt_lock};
        texture_cache.WriteMemory(addr, size);
    }
''',
     '''    {
        if (!::Eden::Performance::GuestCacheLockOrDefer(buffer_cache.mutex)) {
            ::Eden::Performance::DeferWrite(addr, size, ::Eden::Performance::cpu_write_core);
            return false;
        }
        std::lock_guard lock{buffer_cache.mutex, std::adopt_lock};
        if (buffer_cache.OnCPUWrite(addr, size)) {
            return true;
        }
        write_ahead(addr, size);
    }
    {
        if (!::Eden::Performance::GuestCacheLockOrDefer(texture_cache.mutex)) {
            ::Eden::Performance::DeferWrite(addr, size, ::Eden::Performance::cpu_write_core);
            return false;
        }
        std::lock_guard lock{texture_cache.mutex, std::adopt_lock};
        texture_cache.WriteMemory(addr, size);
    }
'''),
    ('''            ::Eden::Performance::GuestCacheLock(buffer_cache.mutex);
            std::lock_guard lock{buffer_cache.mutex, std::adopt_lock};
            lap(&Detail::buffer_wait_ns);
''',
     '''            if (!::Eden::Performance::GuestCacheLockOrDefer(buffer_cache.mutex)) {
                lap(&Detail::buffer_wait_ns);
                ::Eden::Performance::DeferWrite(addr, size, ::Eden::Performance::cpu_write_core);
                return false;
            }
            std::lock_guard lock{buffer_cache.mutex, std::adopt_lock};
            lap(&Detail::buffer_wait_ns);
'''),
    ('''            ::Eden::Performance::GuestCacheLock(texture_cache.mutex);
            std::lock_guard lock{texture_cache.mutex, std::adopt_lock};
            lap(&Detail::texture_wait_ns);
''',
     '''            if (!::Eden::Performance::GuestCacheLockOrDefer(texture_cache.mutex)) {
                lap(&Detail::texture_wait_ns);
                ::Eden::Performance::DeferWrite(addr, size, ::Eden::Performance::cpu_write_core);
                return false;
            }
            std::lock_guard lock{texture_cache.mutex, std::adopt_lock};
            lap(&Detail::texture_wait_ns);
'''),
    # Guest reads may skip the download check while the texture cache lock is held (cpu_read_skip).
    ('''        ::Eden::Performance::GuestCacheLock(texture_cache.mutex);
        std::lock_guard lock{texture_cache.mutex, std::adopt_lock};
        auto area = texture_cache.GetFlushArea(addr, size);''',
     '''        if (::Eden::Performance::cpu_read_skip.load(std::memory_order_relaxed)) {
            if (!texture_cache.mutex.try_lock()) {
                ::Eden::Performance::cpu_read_skipped.fetch_add(1, std::memory_order_relaxed);
                // Empty: HandleRasterizerDownload does not remember it, so the next read checks again.
                return VideoCore::RasterizerDownloadArea{.start_address = addr, .end_address = addr, .preemtive = true};
            }
        } else {
            ::Eden::Performance::GuestCacheLock(texture_cache.mutex);
        }
        std::lock_guard lock{texture_cache.mutex, std::adopt_lock};
        auto area = texture_cache.GetFlushArea(addr, size);'''),
    ('        if (hold_start != 0) ::Eden::Performance::AddSince(::Eden::Performance::draw_cache_hold, hold_start);\n',
     '        if (hold_start != 0) ::Eden::Performance::AddHold(hold_start);\n'),
    # Dynamic vertex input: a stream with instancing on and frequency 0 advances per vertex, as the
    # pipeline's static vertex input (binding_divisors) and OpenGL's divisor 0 take it. Here it was
    # an instance-rate binding with divisor 0, every vertex reading element 0: geometry collapsed
    # (objects vanishing for a frame, a whole scene drawn as one flat colour).
    ('        const bool is_instanced{regs.vertex_stream_instances.IsInstancingEnabled(binding)};\n',
     '        const bool is_instanced{regs.vertex_stream_instances.IsInstancingEnabled(binding) &&\n'
     '                                input_binding.frequency != 0};\n'),
])
# Host conditional rendering (VK_EXT_conditional_rendering, dev_vulkan.h hcr_mode): count each
# decision (EDEN_DEV_GUEST cond= slots 13-19); hcr=exact sends the conditions Eden would draw
# unconditionally, or predicate from a pending host query, to the exact CPU evaluation;
# hcr=cpu evaluates every condition on the CPU and predicates from constant 0/1 buffers.
adapt('src/video_core/renderer_vulkan/vk_query_cache.cpp', 'vulkan_query_cache.cpp', [
    ('#include "video_core/vulkan_common/vulkan_wrapper.h"\n',
     '#include "video_core/vulkan_common/vulkan_wrapper.h"\n#include "dev_vulkan.h"\n#include "performance.h"\n'),
    ('    vk::Buffer hcr_resolve_buffer;\n',
     '    vk::Buffer hcr_resolve_buffer;\n    vk::Buffer hcr_constant_buffer; // hcr=cpu: predicates 0 and 1\n'),
    ('        hcr_resolve_buffer = memory_allocator.CreateBuffer(buffer_ci, MemoryUsage::DeviceLocal);\n    }\n',
     '''        hcr_resolve_buffer = memory_allocator.CreateBuffer(buffer_ci, MemoryUsage::DeviceLocal);
        if (device.IsExtConditionalRendering() && ::Eden::DevVulkan::hcr_mode == 2) {
            VkBufferCreateInfo constant_ci = buffer_ci;
            constant_ci.size = 2 * sizeof(u32);
            constant_ci.usage = VK_BUFFER_USAGE_CONDITIONAL_RENDERING_BIT_EXT;
            hcr_constant_buffer = memory_allocator.CreateBuffer(constant_ci, MemoryUsage::Upload);
            const u32 predicates[2]{0, 1};
            std::memcpy(hcr_constant_buffer.Mapped().data(), predicates, sizeof(predicates));
            hcr_constant_buffer.Flush();
        }
    }
'''),
    ('''bool QueryCacheRuntime::HostConditionalRenderingCompareValue(VideoCommon::LookupData object_1,
                                                             [[maybe_unused]] bool qc_dirty) {
    if (!impl->device.IsExtConditionalRendering()) {
        return false;
    }
    HostConditionalRenderingCompareBCImpl(object_1.address, true, true);
    return true;
}''',
     '''namespace {
// hcr=cpu: Maxwell3D::ProcessQueryCondition's exact evaluation (the read flushes pending GPU
// results), then the driver predicates the draws from a constant buffer. kind: 0 Conditional,
// 1 IfEqual, 2 IfNotEqual.
bool HostConditionalRenderingOnCpu(QueryCacheRuntime& runtime, QueryCacheRuntimeImpl& impl, DAddr address,
                                   unsigned kind) {
    if (address == 0 || !impl.hcr_constant_buffer) {
        ::Eden::Performance::CountCondition(13);
        runtime.EndHostConditionalRendering();
        return false;
    }
    u32 compare[6]{};
    impl.device_memory.ReadBlock(address, compare, sizeof(compare));
    const bool equal = compare[0] == compare[4] && compare[1] == compare[5];
    const bool execute = kind == 0 ? compare[0] != 0 && compare[1] != 0 : (kind == 1 ? equal : !equal);
    ::Eden::Performance::CountCondition(execute ? 17 : 18);
    const bool was_running = impl.is_hcr_running;
    if (was_running) {
        runtime.PauseHostConditionalRendering();
    }
    impl.hcr_setup.buffer = *impl.hcr_constant_buffer;
    impl.hcr_setup.offset = execute ? sizeof(u32) : 0;
    impl.hcr_setup.flags = 0;
    impl.hcr_is_set = true;
    impl.is_hcr_running = false;
    if (was_running) {
        runtime.ResumeHostConditionalRendering();
    }
    return true;
}
} // namespace

bool QueryCacheRuntime::HostConditionalRenderingCompareValue(VideoCommon::LookupData object_1,
                                                             [[maybe_unused]] bool qc_dirty) {
    if (!impl->device.IsExtConditionalRendering()) {
        return false;
    }
    if (::Eden::DevVulkan::hcr_mode == 2) {
        return HostConditionalRenderingOnCpu(*this, *impl, object_1.address, 0);
    }
    if (::Eden::DevVulkan::hcr_mode == 1 && qc_dirty) {
        ::Eden::Performance::CountCondition(19);
        EndHostConditionalRendering();
        return false;
    }
    ::Eden::Performance::CountCondition(16);
    HostConditionalRenderingCompareBCImpl(object_1.address, true, true);
    return true;
}'''),
    ('''    if (!impl->device.IsExtConditionalRendering()) {
        return false;
    }

    const auto check_in_bc = [&](DAddr address) {''',
     '''    if (!impl->device.IsExtConditionalRendering()) {
        return false;
    }
    if (::Eden::DevVulkan::hcr_mode == 2) {
        return HostConditionalRenderingOnCpu(*this, *impl, object_1.address, equal_check ? 1 : 2);
    }

    const auto check_in_bc = [&](DAddr address) {'''),
    ('''    if (!is_in_ac[0] && !is_in_ac[1]) {
        EndHostConditionalRendering();
        return false;
    }

    if (!qc_dirty && !is_in_bc[0] && !is_in_bc[1]) {
        EndHostConditionalRendering();
        return false;
    }
''',
     '''    if (!is_in_ac[0] && !is_in_ac[1]) {
        ::Eden::Performance::CountCondition(13);
        EndHostConditionalRendering();
        return false;
    }

    if (!qc_dirty && !is_in_bc[0] && !is_in_bc[1]) {
        ::Eden::Performance::CountCondition(13);
        EndHostConditionalRendering();
        return false;
    }
    // hcr=exact: a pending host query is not in any buffer yet; the CPU evaluation waits for it.
    if (::Eden::DevVulkan::hcr_mode == 1 && qc_dirty) {
        ::Eden::Performance::CountCondition(19);
        EndHostConditionalRendering();
        return false;
    }
'''),
    ('''            HostConditionalRenderingCompareValueImpl(*objects[j], equal_check);
            return true;''',
     '''            ::Eden::Performance::CountCondition(15);
            HostConditionalRenderingCompareValueImpl(*objects[j], equal_check);
            return true;'''),
    ('''    if (!is_gpu_high) {
        EndHostConditionalRendering();
        return true;
    }

    if (!is_in_bc[0] && !is_in_bc[1]) {
        EndHostConditionalRendering();
        return true;
    }
    HostConditionalRenderingCompareBCImpl(object_1.address, equal_check);''',
     '''    // Eden draws these unconditionally; hcr=exact evaluates them on the CPU instead.
    if (!is_gpu_high || (!is_in_bc[0] && !is_in_bc[1])) {
        ::Eden::Performance::CountCondition(14);
        EndHostConditionalRendering();
        return ::Eden::DevVulkan::hcr_mode != 1;
    }
    ::Eden::Performance::CountCondition(16);
    HostConditionalRenderingCompareBCImpl(object_1.address, equal_check);'''),
])
adapt('src/video_core/renderer_vulkan/vk_swapchain.cpp', 'vulkan_swapchain.cpp', [
    # An acquisition error has no usable image index. Forward it to the existing
    # renderer recovery path instead of indexing or presenting an invalid image.
    ('LOG_ERROR(Render_Vulkan, "vkAcquireNextImageKHR returned {}", string_VkResult(result));',
     'LOG_ERROR(Render_Vulkan, "vkAcquireNextImageKHR returned {}", string_VkResult(result));\n        vk::Check(result);'),
    ('LOG_CRITICAL(Render_Vulkan, "Failed to present with error {}", string_VkResult(result));',
     'LOG_CRITICAL(Render_Vulkan, "Failed to present with error {}", string_VkResult(result));\n        vk::Check(result);'),
])
# Keep the overlay in the existing display composition pass (also used for
# frontend screenshots), excluding guest applet captures. Cache its pipeline.
# Preserve upstream ABI, including consumers whose quoted includes resolve to
# the original header. Display/capture purpose belongs to the draw call.
adapt('src/video_core/present.h', 'include/video_core/present.h', [])
adapt('src/video_core/renderer_vulkan/vk_present_manager.h',
      'include/video_core/renderer_vulkan/vk_present_manager.h', [
    ('#include <mutex>', '#include <mutex>\n#include <exception>'),
    ('    std::jthread present_thread;',
     '    std::exception_ptr present_failure;\n    std::jthread present_thread;'),
])
adapt('src/video_core/renderer_vulkan/vk_present_manager.cpp', 'vulkan_present_manager.cpp', [
    ('#include "video_core/renderer_vulkan/vk_present_manager.h"',
     '#include "video_core/renderer_vulkan/vk_present_manager.h"\n#include "gpu_failure.h"\n#include "performance.h"'),
    # GetRenderFrame runs on the GPU thread: time its free-frame and
    # present-completion waits (FIFO back-pressure on the producer).
    ('    // Wait for free presentation frames\n    std::unique_lock lock{free_mutex};',
     '    // Wait for free presentation frames\n    ::Eden::Performance::Timer present_wait_timer(::Eden::Performance::gpu_present_wait, 0, true);\n    std::unique_lock lock{free_mutex};'),
    ('PresentThread(token);', '''try {
            PresentThread(token);
        } catch (...) {
            const auto error = std::current_exception();
            {
                std::scoped_lock lock{queue_mutex, free_mutex};
                present_failure = error;
                present_queue.clear();
            }
            free_cv.notify_all();
            frame_cv.notify_all();
            Eden::RecordGpuFailure(error);
        }'''),
    ('free_cv.wait(lock, [this] { return !free_queue.empty(); });',
     '''free_cv.wait(lock, [this] { return present_failure || !free_queue.empty(); });
    if (present_failure) std::rethrow_exception(present_failure);'''),
    ('            present_queue.push_back(frame);',
     '            if (present_failure) return;\n            present_queue.push_back(frame);'),
    ('frame_cv.wait(queue_lock, [this] { return present_queue.empty(); });',
     'frame_cv.wait(queue_lock, [this] { return present_failure || present_queue.empty(); });'),
])
# Descriptor buffers: Eden's null buffer (nullDescriptor devices) has device address 0,
# but WriteDescriptorBuffer passed it with the binding's range. RADV then builds a real
# descriptor at GPU address 0; desktop kernels only log the resulting page fault, the PS5
# kills the title (TCP read at VA 0).
# The spec requires a null pAddressInfo (or VK_WHOLE_SIZE) for a null descriptor.
# Development A/B switches for device features (headless/dev_vulkan.h, dev-settings).
adapt('src/video_core/vulkan_common/vulkan_device.cpp', 'vulkan_device.cpp', [
    ('#include <algorithm>', '#include <algorithm>\n#include <cstdio>\n#include "dev_vulkan.h"\n#include "performance.h"'),
    # The allocator counts what it holds itself instead of asking the driver. The driver's figures
    # are wrong on the console: it counts each allocation of graphics memory twice (as VRAM and as
    # visible VRAM), so the allocator saw the budget of the 8 GiB heap used up at 4 GiB. From there
    # it could make no more of its 256 MiB blocks and gave every image memory of its own: 926
    # allocations where 40 blocks had done, a third of what it held unused (1.3 of 3.9 GiB in a large
    # open-world game at 2x), and the shared pool cut into hundreds of pieces. Without the driver's
    # budget its own count stands against four fifths of the heap.
    ('    if (extensions.memory_budget) {\n        flags |= VMA_ALLOCATOR_CREATE_EXT_MEMORY_BUDGET_BIT;\n    }\n',
     '    // The driver\'s budget is not asked for: its count is double (tools/prepare-vulkan-port.py).\n'),
    # "Memory in use" for the texture and buffer caches: on the console, the budget less what is
    # left of the pool the CPU shares with the GPU (performance.h, graphics_memory_free).
    ('u64 Device::GetDeviceMemoryUsage() const {\n',
     'namespace {\n'
     '// The largest block of the shared pool that was free when the device was made: about the most\n'
     '// graphics can be given in this session.\n'
     'u64 graphics_capacity = 0;\n'
     '}\n\n'
     'u64 Device::GetDeviceMemoryUsage() const {\n'
     '    if (const auto free_memory = ::Eden::Performance::graphics_memory_free.load(std::memory_order_relaxed);\n'
     '        free_memory && ::Eden::Performance::graphics_usage_from_pool.load(std::memory_order_relaxed)) {\n'
     '        // The caches evict what is unused 1.6 GiB under the budget and evict hard 0.8 GiB under\n'
     '        // it. Where the pool could never give graphics 6.4 GiB, those marks become a quarter\n'
     '        // and an eighth of what it could give.\n'
     '        const double scale = graphics_capacity != 0 && graphics_capacity < 6400_MiB\n'
     '                                 ? static_cast<double>(6400_MiB) / static_cast<double>(graphics_capacity)\n'
     '                                 : 1.0;\n'
     '        const u64 free_bytes = static_cast<u64>(static_cast<double>(free_memory()) * scale);\n'
     '        return device_access_memory > free_bytes ? device_access_memory - free_bytes : 0;\n'
     '    }\n'),
    ('    extensions.descriptor_buffer = features.descriptor_buffer.descriptorBuffer;',
     '    extensions.descriptor_buffer = features.descriptor_buffer.descriptorBuffer &&\n'
     '        !::Eden::DevVulkan::disable_descriptor_buffer;'),
    ('    features.robustness2.robustBufferAccess2 = VK_FALSE;\n'
     '    features.robustness2.robustImageAccess2 = VK_FALSE;\n'
     '    extensions.robustness_2 = features.robustness2.nullDescriptor;',
     '    if (!::Eden::DevVulkan::robustness2) {\n'
     '        features.robustness2.robustBufferAccess2 = VK_FALSE;\n'
     '        features.robustness2.robustImageAccess2 = VK_FALSE;\n'
     '    }\n'
     '    if (::Eden::DevVulkan::disable_null_descriptor) {\n'
     '        features.robustness2.nullDescriptor = VK_FALSE;\n'
     '    }\n'
     '    extensions.robustness_2 = features.robustness2.nullDescriptor;'),
    ('            (queue_family_properties[*graphics].queueFlags & VK_QUEUE_SPARSE_BINDING_BIT) != 0;',
     '            (queue_family_properties[*graphics].queueFlags & VK_QUEUE_SPARSE_BINDING_BIT) != 0 &&\n'
     '            !::Eden::DevVulkan::disable_sparse;'),
    ('            features.custom_border_color.customBorderColorWithoutFormat;\n    }\n'
     '    RemoveExtensionFeatureIfUnsuitable(extensions.custom_border_color',
     '            features.custom_border_color.customBorderColorWithoutFormat &&\n'
     '            !::Eden::DevVulkan::disable_custom_border;\n    }\n'
     '    RemoveExtensionFeatureIfUnsuitable(extensions.custom_border_color'),
    # dev-settings conditional_rendering=off: guest render-enable conditions are resolved
    # without VK_EXT_conditional_rendering (the path Eden takes on drivers without it).
    ('    // VK_EXT_border_color_swizzle\n',
     '    if (::Eden::DevVulkan::disable_conditional_rendering) {\n'
     '        extensions.conditional_rendering = false;\n    }\n'
     '    // VK_EXT_border_color_swizzle\n'),
    # The heaps and the budget the texture/buffer caches size themselves from.
    ('            device_access_memory = std::min<u64>(device_access_memory, normal_memory + scaler_memory);\n'
     '        }\n    }\n}\n',
     '            device_access_memory = std::min<u64>(device_access_memory, normal_memory + scaler_memory);\n'
     '        }\n    }\n'
     '    if (const auto free_memory = ::Eden::Performance::graphics_memory_free.load(std::memory_order_relaxed)) {\n'
     '        graphics_capacity = free_memory();\n'
     '    }\n'
     '    std::printf("EDEN_VULKAN_MEMORY integrated=%d heaps=%zu local=%llu initial_usage=%llu device_access=%llu "\n'
     '                "capacity=%llu\\n",\n'
     '                int(is_integrated), valid_heap_memory.size(), static_cast<unsigned long long>(local_memory),\n'
     '                static_cast<unsigned long long>(device_initial_usage),\n'
     '                static_cast<unsigned long long>(device_access_memory),\n'
     '                static_cast<unsigned long long>(graphics_capacity));\n}\n'),
])
# Development GPU fault probe (dev_vulkan.h, submit_sync=on): wait for every
# submission, so the CPU never records against work the GPU has not finished.
GPU_TIME_HELPERS = r'''
namespace {
// GPU execution time, for the FPS overlay (performance.h, gpu_time_wanted) and for the
// development report (dev_vulkan.h gpu_time): timestamps at the start and end
// of every scheduler command buffer, summed once the GPU has run them and printed every
// 5 s as EDEN_GPU_TIME. Worker thread only.
struct GpuTimeProbe {
    static constexpr u32 SLOTS = 512;
    vk::QueryPool pool;
    PFN_vkCmdWriteTimestamp write{};
    double period_ns{};
    u64 next{}, first_pending{};
    u32 current{};
    u64 busy_ns{}, max_ns{}, submissions{};
    std::chrono::steady_clock::time_point report{};
    bool failed{};
    bool stamped{}; // the command buffer being recorded has its first timestamp
} gpu_time;

bool GpuTimeWanted() {
    return ::Eden::DevVulkan::gpu_time || ::Eden::Performance::gpu_time_wanted.load(std::memory_order_relaxed);
}
void GpuTimeGaveUp() {
    gpu_time.failed = true;
    ::Eden::Performance::gpu_time_failed.store(true, std::memory_order_relaxed);
}

void GpuTimeBegin(const Device& device, vk::CommandBuffer cmdbuf) {
    gpu_time.stamped = false;
    if (!GpuTimeWanted() || gpu_time.failed) return;
    if (!gpu_time.write) {
        const auto& dld = device.GetDispatchLoader();
        gpu_time.write = reinterpret_cast<PFN_vkCmdWriteTimestamp>(
            dld.vkGetDeviceProcAddr(*device.GetLogical(), "vkCmdWriteTimestamp"));
        gpu_time.period_ns = device.GetPhysical().GetProperties().limits.timestampPeriod;
        if (!gpu_time.write || gpu_time.period_ns <= 0) { GpuTimeGaveUp(); return; }
        gpu_time.pool = device.GetLogical().CreateQueryPool({
            .sType = VK_STRUCTURE_TYPE_QUERY_POOL_CREATE_INFO,
            .pNext = nullptr,
            .flags = 0,
            .queryType = VK_QUERY_TYPE_TIMESTAMP,
            .queryCount = GpuTimeProbe::SLOTS * 2,
            .pipelineStatistics = 0,
        });
        gpu_time.report = std::chrono::steady_clock::now();
    }
    if (gpu_time.next - gpu_time.first_pending >= GpuTimeProbe::SLOTS) {
        GpuTimeGaveUp(); // results stopped arriving; never overwrite a pending slot
        std::printf("EDEN_GPU_TIME failed=ring\n");
        return;
    }
    gpu_time.current = static_cast<u32>(gpu_time.next++ % GpuTimeProbe::SLOTS);
    cmdbuf.ResetQueryPool(*gpu_time.pool, gpu_time.current * 2, 2);
    gpu_time.write(*cmdbuf, VK_PIPELINE_STAGE_TOP_OF_PIPE_BIT, *gpu_time.pool, gpu_time.current * 2);
    gpu_time.stamped = true;
}

void GpuTimeEnd(vk::CommandBuffer cmdbuf) {
    if (!gpu_time.stamped) return;
    gpu_time.write(*cmdbuf, VK_PIPELINE_STAGE_BOTTOM_OF_PIPE_BIT, *gpu_time.pool, gpu_time.current * 2 + 1);
}

void GpuTimeCollect(const Device& device) {
    if (gpu_time.failed || !gpu_time.write) return;
    while (gpu_time.first_pending + 1 < gpu_time.next) {
        const u32 slot = static_cast<u32>(gpu_time.first_pending % GpuTimeProbe::SLOTS);
        std::array<u64, 2> stamps{};
        if (device.GetLogical().GetQueryResults(*gpu_time.pool, slot * 2, 2, sizeof(stamps), stamps.data(),
                                               sizeof(u64), VK_QUERY_RESULT_64_BIT) != VK_SUCCESS) break;
        const u64 ns = stamps[1] > stamps[0]
                           ? static_cast<u64>(double(stamps[1] - stamps[0]) * gpu_time.period_ns) : 0;
        gpu_time.busy_ns += ns;
        ::Eden::Performance::gpu_time_busy_ns.fetch_add(ns, std::memory_order_relaxed);
        ::Eden::Performance::gpu_time_results.fetch_add(1, std::memory_order_relaxed);
        gpu_time.max_ns = (std::max)(gpu_time.max_ns, ns);
        ++gpu_time.submissions;
        ++gpu_time.first_pending;
    }
    const auto now = std::chrono::steady_clock::now();
    const auto wall = std::chrono::duration_cast<std::chrono::nanoseconds>(now - gpu_time.report).count();
    if (wall >= 5'000'000'000 && ::Eden::DevVulkan::gpu_time) {
        std::printf("EDEN_GPU_TIME wall_ms=%.1f busy_ms=%.1f submissions=%llu max_ms=%.2f\n", wall / 1e6,
                    gpu_time.busy_ns / 1e6, static_cast<unsigned long long>(gpu_time.submissions),
                    gpu_time.max_ns / 1e6);
        gpu_time.busy_ns = gpu_time.max_ns = gpu_time.submissions = 0;
        gpu_time.report = now;
    }
}
} // namespace
'''
adapt('src/video_core/renderer_vulkan/vk_scheduler.cpp', 'vulkan_scheduler.cpp', [
    ('#include <memory>', '#include <memory>\n#include <array>\n#include <atomic>\n#include <chrono>\n#include <cstdio>\n#include "dev_vulkan.h"\n#include "performance.h"'),
    ('namespace Vulkan {\n', 'namespace Vulkan {\n' + GPU_TIME_HELPERS),
    ('        .pInheritanceInfo = nullptr,\n    });\n    current_upload_cmdbuf = vk::CommandBuffer(command_pool->Commit(), device.GetDispatchLoader());',
     '        .pInheritanceInfo = nullptr,\n    });\n    GpuTimeBegin(device, current_cmdbuf);\n'
     '    current_upload_cmdbuf = vk::CommandBuffer(command_pool->Commit(), device.GetDispatchLoader());'),
    ('        upload_cmdbuf.End();\n        cmdbuf.End();\n',
     '        upload_cmdbuf.End();\n        GpuTimeEnd(cmdbuf);\n        cmdbuf.End();\n'),
    ('            vk::Check(result);\n            break;\n        }\n    });\n    chunk->MarkSubmit();',
     '            vk::Check(result);\n            break;\n        }\n        GpuTimeCollect(device);\n    });\n    chunk->MarkSubmit();'),
    ('    const u64 signal_value = SubmitExecution(signal_semaphore, wait_semaphore);\n'
     '    AllocateNewContext();\n    return signal_value;',
     '    const u64 signal_value = SubmitExecution(signal_semaphore, wait_semaphore);\n'
     '    if (::Eden::DevVulkan::sync_submissions) {\n        Wait(signal_value);\n    }\n'
     '    AllocateNewContext();\n    return signal_value;'),
])
adapt('src/video_core/renderer_vulkan/pipeline_helper.h',
      'include/video_core/renderer_vulkan/pipeline_helper.h', [
    ('            VkDescriptorGetInfoEXT get_info{',
     '            const VkDescriptorAddressInfoEXT* const buffer_info{\n'
     '                entry.address.address != 0 ? &address_info : nullptr};\n'
     '            VkDescriptorGetInfoEXT get_info{'),
    ('get_info.data.pUniformBuffer = &address_info;', 'get_info.data.pUniformBuffer = buffer_info;'),
    ('get_info.data.pStorageBuffer = &address_info;', 'get_info.data.pStorageBuffer = buffer_info;'),
    ('get_info.data.pUniformTexelBuffer = &address_info;', 'get_info.data.pUniformTexelBuffer = buffer_info;'),
    ('get_info.data.pStorageTexelBuffer = &address_info;', 'get_info.data.pStorageTexelBuffer = buffer_info;'),
])
adapt('src/video_core/renderer_vulkan/vk_blit_screen.h',
      'include/video_core/renderer_vulkan/vk_blit_screen.h', [
    ('VkFormat current_swapchain_view_format);',
     'VkFormat current_swapchain_view_format, bool draw_hud = false);'),
])
adapt('src/video_core/renderer_vulkan/renderer_vulkan.h',
      'include/video_core/renderer_vulkan/renderer_vulkan.h', [
    ('    void Composite(', '    void PresentLoading();\n    void Composite('),
    ('#ifdef HAS_LSFG\n#include "video_core/renderer_vulkan/present/frame_gen.h"\n#endif',
     '#ifdef HAS_LSFG\n#include "video_core/renderer_vulkan/present/frame_gen.h"\n#endif\n'
     '#ifdef HAS_MIHAWKGEN\n#include "mihawkgen.h"\n#include "mihawkgen_bridge.h"\n#endif'),
    ('#ifdef HAS_LSFG\n    FrameGen frame_gen;\n#endif',
     '#ifdef HAS_LSFG\n    FrameGen frame_gen;\n#endif\n'
     '#ifdef HAS_MIHAWKGEN\n    Eden::MihawkGen mihawkgen_;\n    bool mihawkgen_init_{};\n#endif'),
])
adapt('src/video_core/renderer_vulkan/renderer_vulkan.cpp', 'vulkan_renderer.cpp', [
    ('#include "video_core/renderer_vulkan/renderer_vulkan.h"',
     '#include "video_core/renderer_vulkan/renderer_vulkan.h"\n#include "display_refresh.h"\n'
     '#include "diagnostics.h"\n#include "hud.h"'),
    # The overlay's resolution piece (hud.h): the guest's own picture, taken as it is handed to the
    # display. The OpenGL renderer does not say, so the piece stays off there (vulkan_loading.inc
    # does the same for the loading screen).
    ('void RendererVulkan::Composite(std::span<const Tegra::FramebufferConfig> framebuffers) {',
     'void RendererVulkan::Composite(std::span<const Tegra::FramebufferConfig> framebuffers) {\n'
     + (port / 'vulkan_guest_resolution.inc').read_text()),
    # The HUD counted the guest rate only: OnFrameDisplayed() runs once per Composite(), while the
    # frames frame generation adds are presented through PresentManager::Present() (hud.h). Count
    # every frame handed to the present manager.
    ('        present_manager.Present(generated);\n    }',
     '        present_manager.Present(generated);\n'
     '        Eden::CountPresentedFrame();\n'
     '    }'),
    # A frame the display has no refresh for is not presented: a game patched for more frames
    # than the output shows keeps its pace instead of waiting for a refresh per frame
    # (headless/display_refresh.h). The frame still ends as any other.
    ('    RenderScreenshot(framebuffers);\n    Frame* frame = present_manager.GetRenderFrame();',
     '    RenderScreenshot(framebuffers);\n'
     '    if (::Eden::Display::SkipFrame()) {\n'
     '        gpu.RendererFrameEndNotify();\n'
     '        rasterizer.TickFrame();\n'
     '        return;\n'
     '    }\n'
     '    Frame* frame = present_manager.GetRenderFrame();'),
    ('    Report();', '    PresentLoading();\n    Report();'),
    ('swapchain.GetImageViewFormat());', 'swapchain.GetImageViewFormat(), true);'),
    ('layout, 1, format);', 'layout, 1, format, true);'),
    ('void RendererVulkan::Report() const {',
     (port / 'vulkan_loading.inc').read_text() + '\nvoid RendererVulkan::Report() const {'),
    # Present() only records the hand-off into a fresh chunk. Dispatch it now so
    # the present thread gets this frame immediately instead of after the
    # producer's next 8-draw dispatch (upstream does this only with LSFG).
    ('    present_manager.Present(frame);\n#ifdef HAS_LSFG\n    scheduler.DispatchWork();\n#endif',
     '    present_manager.Present(frame);\n    Eden::CountPresentedFrame();\n'
     '    scheduler.DispatchWork();'),
    # MihawkGen neural frame generation: skip the LSFG block when MihawkGen is active,
    # and run MihawkGen's own present path instead (headless/vulkan_mihawkgen.inc).
    ('#ifdef HAS_LSFG\n    void(frame_gen.WantedGenerations',
     '#ifdef HAS_LSFG\n'
     '#ifndef HAS_MIHAWKGEN\n'
     '#define EDEN_LSFG_GATE true\n'
     '#else\n'
     '#define EDEN_LSFG_GATE (!Eden::MihawkGenBridge::active.load(std::memory_order_relaxed))\n'
     '#endif\n'
     '    if (EDEN_LSFG_GATE) {\n'
     '    void(frame_gen.WantedGenerations'),
    ('        Eden::CountPresentedFrame();\n    }\n#endif',
     '        Eden::CountPresentedFrame();\n    }\n    } // LSFG gate\n#endif\n'
     + (port / 'vulkan_mihawkgen.inc').read_text()),
    ('} // namespace Vulkan', '''} // namespace Vulkan
namespace Eden {
void PresentVulkanLoading(VideoCore::RendererBase& renderer) {
    static_cast<Vulkan::RendererVulkan&>(renderer).PresentLoading();
}
}'''),
    # EmuHub in-game overlay, checked against the generated presenter.
    ("""// SPDX-FileCopyrightText: Copyright 2026 Eden Emulator Project
// SPDX-License-Identifier: GPL-3.0-or-later

""", """#include <chrono>
// SPDX-FileCopyrightText: Copyright 2026 Eden Emulator Project
// SPDX-License-Identifier: GPL-3.0-or-later

"""),
    ("""    void(device.GetLogical().WaitIdle());
}

void RendererVulkan::Composite(std::span<const Tegra::FramebufferConfig> framebuffers) {
// The game's own picture (hud.h's resolution piece): the size of the frame the guest handed to
// the display, with a cropped layer counted as the part that is shown, as frame generation's own
""", """    void(device.GetLogical().WaitIdle());
}

// Draw the menu on the game itself. Use a blank fallback only when the guest
// stops presenting, so it cannot alternate with normal frames during play.
static std::atomic<long long> last_game_present_ms{0};
static long long menu_now_ms() {
    return std::chrono::duration_cast<std::chrono::milliseconds>(
        std::chrono::steady_clock::now().time_since_epoch()).count();
}
void RendererVulkan::Composite(std::span<const Tegra::FramebufferConfig> framebuffers) {
// The game's own picture (hud.h's resolution piece): the size of the frame the guest handed to
// the display, with a cropped layer counted as the part that is shown, as frame generation's own
"""),
    ("""    }
    Frame* frame = present_manager.GetRenderFrame();

    scheduler.RequestOutsideRenderPassOperationContext();
    blit_swapchain.DrawToFrame(device, rasterizer, frame, framebuffers,
                               render_window.GetFramebufferLayout(),
""", """    }
    Frame* frame = present_manager.GetRenderFrame();

    const auto menu_state = Eden::SwitchMenu::view.load(std::memory_order_acquire);
    const auto menu_generation =
        static_cast<Eden::SwitchMenu::Page>(menu_state & 0xffu) == Eden::SwitchMenu::Page::closed
            ? 0u : static_cast<std::uint32_t>(menu_state >> 32);
    const auto menu_ticket = Eden::SwitchMenu::BeginPresentation(frame, menu_generation);
    scheduler.RequestOutsideRenderPassOperationContext();
    blit_swapchain.DrawToFrame(device, rasterizer, frame, framebuffers,
                               render_window.GetFramebufferLayout(),
"""),
    ("""    scheduler.Flush(*frame->render_ready);

    present_manager.Present(frame);
    Eden::CountPresentedFrame();
    scheduler.DispatchWork();

""", """    scheduler.Flush(*frame->render_ready);

    present_manager.Present(frame);
    if (Eden::SwitchMenu::FullyDrawn(menu_ticket, menu_generation))
        Eden::SwitchMenu::MarkPresented(menu_generation);
    Eden::SwitchMenu::EndPresentation(menu_ticket);
    last_game_present_ms.store(menu_now_ms(),std::memory_order_relaxed);
    Eden::CountPresentedFrame();
    scheduler.DispatchWork();

"""),
    ("""// Runs on the existing GPU worker, before the first guest Composite. Reuse its
// swapchain and composition pass without guest captures or FPS notifications.
void RendererVulkan::PresentLoading() {
    const auto menu_state = Eden::SwitchMenu::view.load(std::memory_order_acquire);
    const auto menu_generation =
        static_cast<Eden::SwitchMenu::Page>(menu_state & 0xffu) == Eden::SwitchMenu::Page::closed
""", """// Runs on the existing GPU worker, before the first guest Composite. Reuse its
// swapchain and composition pass without guest captures or FPS notifications.
void RendererVulkan::PresentLoading() {
    if (Eden::SwitchMenu::Open() &&
        menu_now_ms()-last_game_present_ms.load(std::memory_order_relaxed)<300) return;
    const auto menu_state = Eden::SwitchMenu::view.load(std::memory_order_acquire);
    const auto menu_generation =
        static_cast<Eden::SwitchMenu::Page>(menu_state & 0xffu) == Eden::SwitchMenu::Page::closed
"""),
])
adapt('src/video_core/renderer_vulkan/present/window_adapt_pass.h',
      'include/video_core/renderer_vulkan/present/window_adapt_pass.h', [
    # The overlay and the loading screen are drawn in this pass when it is given the allocator
    # their picture's memory comes from (vulkan_hud_prepare.inc).
    ('class RasterizerVulkan;\n\nclass WindowAdaptPass final {',
     'class RasterizerVulkan;\nclass MemoryAllocator;\n\nclass WindowAdaptPass final {'),
    ('const Layout::FramebufferLayout& layout, Frame* dst);',
     'const Layout::FramebufferLayout& layout, Frame* dst, MemoryAllocator* hud_memory = nullptr);'),
    ('    vk::Pipeline coverage_pipeline;',
     '    vk::Pipeline coverage_pipeline;\n    vk::PipelineLayout hud_layout;\n    vk::Pipeline hud_pipeline;\n'
     '    vk::Image hud_art;\n    vk::ImageView hud_art_view;\n    vk::Sampler hud_sampler;\n'
     '    vk::DescriptorSetLayout hud_set_layout;\n    vk::DescriptorPool hud_pool;\n'
     '    vk::DescriptorSets hud_sets;'),
])
adapt('src/video_core/renderer_vulkan/present/window_adapt_pass.cpp', 'vulkan_window_adapt_pass.cpp', [
    ('#include "core/frontend/framebuffer_layout.h"',
     '#include "core/frontend/framebuffer_layout.h"\n#include "hud.h"\n#include "loading_art.h"\n'
     '#include "vulkan_hud_shaders.h"'),
    ('const Layout::FramebufferLayout& layout, Frame* dst) {',
     'const Layout::FramebufferLayout& layout, Frame* dst, MemoryAllocator* hud_memory) {'),
    ('    scheduler.Record([=](vk::CommandBuffer cmdbuf) {',
     (port / 'vulkan_hud_prepare.inc').read_text() + '\n    scheduler.Record([=](vk::CommandBuffer cmdbuf) {'),
    ('        cmdbuf.EndRenderPass();',
     (port / 'vulkan_hud_draw.inc').read_text() + '\n        cmdbuf.EndRenderPass();'),
    # EmuHub in-game overlay, checked against the generated presenter.
    ("""// SPDX-FileCopyrightText: Copyright 2026 Eden Emulator Project
// SPDX-License-Identifier: GPL-3.0-or-later

""", """#include "emuhub_native_frame.h"
// SPDX-FileCopyrightText: Copyright 2026 Eden Emulator Project
// SPDX-License-Identifier: GPL-3.0-or-later

"""),
    ("""            }
            cmdbuf.PushConstants(hud_pipeline_layout, VK_SHADER_STAGE_FRAGMENT_BIT, constants);
            cmdbuf.Draw(4, 1, 0, 0);
        }

        // Draw the four EmuHub menu rows after the guest or loading picture. This
""", """            }
            cmdbuf.PushConstants(hud_pipeline_layout, VK_SHADER_STAGE_FRAGMENT_BIT, constants);
            cmdbuf.Draw(4, 1, 0, 0);
            if (loading && !menu_generation && render_area.height && render_area.width) {
                const auto unit = [&](unsigned d) {return render_area.height*d/1080u;};
                const auto width_px=unit(320);
                if (width_px && render_area.width>=width_px) {
                    static constexpr uint32_t pixels[61][20]={{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973820u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3149647052u,3149642683u,3149642683u,3435973563u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973820u,3435973563u,3149642939u,3435973580u,3435973836u,3150761164u,3149642700u,3435973835u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3167538380u,3435973836u,3435973820u,3435973836u,3434925260u,3435973836u,3435973836u,3435973836u},
{3435973836u,2000080076u,2012116855u,2004252519u,3435906679u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3419196620u,2290365291u,3419131447u,1145324345u,3435902787u,3435973836u,2043399372u,2004370500u,3435973577u,3435973836u},
{3435973836u,286506172u,286331153u,286331153u,3434885936u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3419196620u,1145184846u,3149645346u,1145324583u,3435902754u,3435973836u,1223474380u,1109533218u,3435973577u,3435973836u},
{3435973836u,1350844u,0u,0u,3418756912u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3419196620u,1145324615u,2092745540u,2290649155u,3435908740u,3435973836u,1212795852u,1109533218u,3435973577u,3435973836u},
{3435973836u,228540u,286261248u,273u,3418848864u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3166489804u,1145324103u,1824241540u,1145325636u,3435907460u,3435973836u,676252620u,1948394018u,3435973820u,3435973836u},
{3435973836u,228540u,286261248u,1u,3149494641u,3166419899u,3150761147u,3434855611u,3149642700u,3167538107u,2612771771u,608453191u,2076954228u,1145324616u,3149642100u,3149647035u,679984059u,3827442210u,3434855355u,3435973836u},
{3435973836u,93131u,0u,0u,3435887073u,3435973836u,3434855372u,3419196620u,3435973836u,3435969740u,2630667468u,572662308u,2043398516u,1145324612u,3435974116u,3435969740u,680058060u,2485396002u,3150761164u,3435973836u},
{3435973836u,14796u,858984448u,70451u,2658791059u,2004327401u,2043464942u,3164530551u,2576841163u,4207724953u,2040428409u,572662306u,2411444596u,1145324612u,4008146808u,4008430574u,612951934u,2015642692u,3432478791u,3435973835u},
{3435973836u,6091u,2577272832u,3827859177u,572680167u,823202594u,309958531u,3347329297u,858854332u,533525299u,2201030929u,572662306u,2395786472u,1145324612u,608313992u,1111988610u,612508194u,608453700u,3072476194u,3435973820u},
{3435973836u,286332876u,2576953344u,3883396841u,1006u,369u,270608u,1913651200u,924u,398222096u,1929379840u,572662308u,1201598183u,1145324610u,1145324622u,1143499140u,1115964484u,1109673028u,1111770180u,3435973563u},
{3435973836u,286332860u,2658611201u,2523393774u,377u,17u,77824u,536870912u,1006u,398225200u,3875536896u,572662338u,608445000u,1145324612u,1145324622u,1143507428u,1122518084u,1145324612u,608453700u,3435973575u},
{3167538380u,286332060u,286261521u,855642385u,55u,257u,12561u,805306368u,375u,110950704u,1997537280u,572802114u,1145324612u,2219066436u,1145324583u,1143507432u,1115112516u,1145324612u,1145324612u,3435969682u},
{3167538380u,286261628u,17u,3858759680u,55u,0u,65809u,805306368u,103u,60619056u,1191182336u,572802114u,1145184802u,2183414852u,574899239u,1143246568u,1111958084u,1145324612u,574899268u,3435969650u},
{3435973836u,286339452u,286331153u,3876585472u,269553943u,286339856u,319885585u,268435472u,1114174u,32292400u,772800512u,572671010u,572662306u,1914839586u,572662308u,572685976u,572989986u,2183275042u,572662308u,3435969652u},
{3419196620u,2004321387u,858993732u,3910140211u,286331159u,856791393u,2036404531u,806424849u,17895737u,275634032u,1311768593u,2219345988u,1145324612u,3829679172u,1145324610u,1145208471u,1143882820u,3997451332u,1145324622u,3435907908u},
{3419196620u,2004305017u,860112759u,2570064691u,286470967u,856923795u,4025946931u,806424849u,17895739u,292277985u,1197473809u,2223540360u,2290649224u,3896805512u,1145324610u,1145212574u,2284291140u,4007938184u,1149535374u,3435907908u},
{3419196620u,2004321358u,1734751031u,3915461427u,322122550u,859019678u,2080060211u,1611731217u,286331161u,288995699u,1215303953u,1149798536u,2219057700u,2001242248u,2219066434u,1149402782u,2284287044u,3921102984u,1216906318u,3435973492u},
{3419196620u,2004318023u,3919167287u,3890710398u,322122547u,859007897u,1773875507u,2433814801u,286339862u,287230438u,2222002449u,3901261960u,2230220935u,1195935880u,2219066434u,2290372334u,2286216328u,4006496392u,2290648110u,3435969652u},
{3167538380u,2004318023u,2577000759u,2577301225u,858993459u,858995609u,966353203u,2433815347u,286470931u,856923110u,2229473553u,3897067656u,2222909310u,1313376392u,2223260740u,2290624750u,2286085256u,2394835080u,2290649160u,3435969764u},
{2629618892u,2004318018u,2576840246u,1765177753u,1664312115u,859007385u,381645107u,3004379955u,322122547u,858863971u,2222330129u,3897067656u,2219744187u,776505480u,1149798532u,2290631751u,2290279560u,2296662152u,1216907394u,3435969684u},
{3971796172u,2004318082u,1719105127u,387134310u,1634100787u,859007385u,381678387u,3054711603u,858993459u,858985267u,2222395667u,3897067656u,2286460092u,776505480u,1216907400u,2290649154u,2290251912u,1143113864u,1216907400u,3435973559u},
{2092747980u,2004318068u,1735882615u,993211238u,2472961587u,858994585u,918549299u,4128453427u,858993459u,858993459u,2286359347u,2655553672u,2284383163u,1317308552u,2290649224u,2290649224u,2290255944u,2290649224u,2223540360u,3435973577u},
{2076953804u,2004318084u,1717991287u,996356915u,3006686771u,858994623u,916452915u,4281545523u,858993459u,858993459u,2286826291u,3196618888u,2286480828u,1316259976u,2290649224u,2290649224u,2290370632u,2290649224u,3834153096u,3435973820u},
{1238093004u,2004318084u,862349175u,962671411u,3056809523u,858994335u,862650163u,4281545523u,858993462u,858993459u,2286826291u,3196356744u,2286190027u,2397341832u,2290649220u,2290648200u,2290624328u,2290648200u,3192424584u,3435973835u},
{667667660u,859063364u,858993459u,329331507u,4128453427u,858993151u,829161267u,4284560179u,858992954u,858992947u,2286379315u,3379857544u,2286062539u,2296678536u,2290649156u,2290648132u,2290624584u,2290631816u,3420735624u,3435973835u},
{415026380u,1714631475u,858993507u,919802163u,1714500451u,322122751u,859530801u,2942513971u,286339947u,288449841u,572809489u,3380888098u,572673739u,2006458914u,608445006u,572662404u,608315522u,1145337924u,3167633956u,3435973836u},
{3921464524u,2577002102u,2129587945u,4133906023u,1701209855u,1718615983u,4294702677u,3059045718u,1431764908u,1431662422u,862348629u,3420874339u,2288466379u,3956181128u,2290639703u,2290648199u,2290649224u,1216907128u,3418134340u,3435973836u},
{3435973836u,4294967273u,4294967295u,4294338159u,4284940287u,1728052426u,4291559414u,3489031935u,1432353740u,1718615039u,1718616054u,3434047334u,2004810443u,3167526638u,2666428015u,4008146814u,4008636030u,2022211230u,3435908254u,3435973836u},
{3150761164u,3435973836u,3435973836u,3435973836u,3435973836u,3435973820u,3435973836u,3435977389u,3132935372u,3435973836u,3435834076u,3435973836u,3435973836u,3419131084u,3435903948u,3435973836u,3435973836u,3434863820u,3435969484u,3435973836u},
{3435973836u,3149642683u,3149642683u,3166419899u,3433806779u,2863312348u,1459473354u,2862962005u,3435969739u,4207664332u,3210040661u,3434855354u,3153771468u,3435969467u,3150761163u,3149642683u,3149642683u,3167538107u,3435973819u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,1431698124u,3438630229u,3402409469u,1432014301u,2773833045u,3722304715u,3394612397u,3435969979u,3435973836u,3435973836u,3435973836u,3418082508u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,2863311533u,4294967295u,1431655882u,1609913845u,3433387349u,1431690444u,2773874005u,3435973852u,4116011724u,3150761181u,4294967290u,3668617898u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,4241280204u,1431655765u,1431655765u,1442471845u,1431655765u,1431655765u,1610590975u,4116010325u,4116706655u,1431655775u,2862964565u,1431655765u,1431655765u,3435974095u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,2899102924u,1431655765u,1431655765u,1432337573u,1431655765u,1431655765u,1437377877u,1398101333u,1431655733u,1431655253u,4116010325u,1431655765u,1431655765u,3435973834u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3721186508u,2863311581u,1431677644u,894656341u,1431655253u,1442557781u,1431527253u,1431655763u,1431655253u,2773832531u,3722291885u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973837u,3150761164u,1431677917u,1431655765u,1432024405u,1442622639u,1431698607u,1431698165u,1431655765u,3701822805u,3434855357u,3704409292u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,2857762012u,2863617530u,2863446703u,1433185740u,3722107611u,2864565450u,4289373690u,3452754607u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,2896538828u,3435900364u,3436039372u,2784812237u,3453799644u,3435908300u,3435973835u,3436039116u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3452751052u,3436039133u,3435973837u,3435973836u,3435973836u,3435973836u,3721190876u,3435973837u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3436039372u,3435973836u,3435973836u,3452751052u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u}};
                    for(unsigned v=0;v<61;++v){
                        const auto x=(render_area.width-width_px)/2u,y=unit(465+2*v),h=unit(467+2*v)-y;
                        if(!h)continue;
                        Eden::HudSnapshot strip{};
                        strip.x=x;strip.y=y;strip.width=2*render_area.height;strip.loading=0xee000008u;
                        for(unsigned k=0;k<20;++k)strip.glyphs[k]=pixels[v][k];
                        const VkRect2D clip{{static_cast<int32_t>(x),static_cast<int32_t>(y)},{width_px,h}};
                        const VkViewport box{float(x),float(y),float(width_px),float(h),0,1};
                        cmdbuf.SetViewport(0,box);cmdbuf.SetScissor(0,clip);
                        cmdbuf.PushConstants(hud_pipeline_layout,VK_SHADER_STAGE_FRAGMENT_BIT,strip);
                        cmdbuf.Draw(4,1,0,0);
                    }
                }
            }
        }

        // Draw the four EmuHub menu rows after the guest or loading picture. This
"""),
    ("""        if (hud_graphics_pipeline != VK_NULL_HANDLE &&
            Eden::SwitchMenu::FitsVulkanMenu(render_area.width, render_area.height, hud_memory) &&
            static_cast<Eden::SwitchMenu::Page>(menu_state & 0xffu) != Eden::SwitchMenu::Page::closed) {
            unsigned rows_drawn = 0;
            for (unsigned row = 0; row < Eden::SwitchMenu::kRows; ++row) {
                auto line = Eden::GetVulkanMenuLine(menu_state, row);
                const auto x = hud_units(line.x), y = hud_units(line.y);
                const auto w = hud_units(Eden::SwitchMenu::kWidth);
                const auto h = hud_units(Eden::SwitchMenu::kHeight);
                if (!w || !h || x + w > render_area.width || y + h > render_area.height) break;
                const VkRect2D scissor{{static_cast<int32_t>(x), static_cast<int32_t>(y)}, {w, h}};
                const VkViewport viewport{static_cast<float>(x), static_cast<float>(y),
""", """        if (hud_graphics_pipeline != VK_NULL_HANDLE &&
            Eden::SwitchMenu::FitsVulkanMenu(render_area.width, render_area.height, hud_memory) &&
            static_cast<Eden::SwitchMenu::Page>(menu_state & 0xffu) != Eden::SwitchMenu::Page::closed) {
            unsigned page=(menu_state>>9)&7u, cursor=(menu_state>>12)&7u;
            const unsigned res=(menu_state>>15)&15u, filter=(menu_state>>19)&15u;
            const bool error=menu_state&(1u<<23);
            const char* words[8]={"MENU","RESUME GAME","VIDEO SETTINGS","CONTROLS","CORE OPTIONS","ADVANCED","SELECT       BACK","RETURN TO EMUHUB"};
            Eden::NativeView::Frame native{};
            if(page==6){
                native=Eden::NativeView::read();
                cursor=native.cursor;
                for(unsigned k=0;k<8;++k)words[k]=native.line[k];
            }else if(page==7){
                words[0]="MORE";
                words[1]="ORIGINAL MENU";
                words[2]="SOUND AND VIBRATION";
                words[3]="BACK";
            }else if(page==1){
                words[0]="INPUT";
                words[1]=(menu_state&(1u<<24))?"SWAP A / B      SWAPPED":"SWAP A / B";
                words[2]=(menu_state&(1u<<25))?"SWAP X / Y      SWAPPED":"SWAP X / Y";
                words[3]="BACK";
                words[4]="";
                words[5]="THIS SESSION ONLY";
            }else if(page==2){
                static constexpr const char* sizes[]={"RESOLUTION       DEFAULT","RESOLUTION          0.5X","RESOLUTION         0.75X","RESOLUTION            1X","RESOLUTION          1.5X","RESOLUTION            2X","RESOLUTION            3X","RESOLUTION            4X"};
                static constexpr const char* filters[]={"UPSCALING        DEFAULT","UPSCALING       BILINEAR","UPSCALING            FSR","UPSCALING        BICUBIC","UPSCALING        NEAREST","UPSCALING           FSR3"};
                words[0]="CORE";
                words[1]=sizes[res<8?res:0];
                words[2]=filters[filter<6?filter:0];
                words[3]="USE CORE DEFAULTS";
                words[4]=error?"SAVE FAILED - RETRY":"SAVE FOR NEXT LAUNCH";
                words[5]="DISCARD AND GO BACK";
            }else if(page==4){
                const auto mute=(menu_state>>26)&3u, vibration=(menu_state>>28)&3u;
                words[0]="AUDIO";
                words[1]=mute==1?"GAME AUDIO            ON":mute==2?"GAME AUDIO           OFF":"GAME AUDIO       DEFAULT";
                words[2]=vibration==1?"VIBRATION            OFF":vibration==2?"VIBRATION             ON":"VIBRATION        DEFAULT";
                words[3]="USE CORE DEFAULTS";
                words[4]=error?"SAVE FAILED - RETRY":"SAVE FOR NEXT LAUNCH";
                words[5]="DISCARD AND GO BACK";
            }else if(page==5){
                words[0]="VIDEO";
                words[1]="TOGGLE FPS AND RESUME";
                words[2]="BACK";words[3]=words[4]="";
                words[5]="SHOW OR HIDE FRAME RATE";
            }else if(page==3){
                words[0]="EXIT";
                words[1]="RETURN TO EMUHUB?";
                words[2]="UNSAVED PROGRESS MAY BE LOST";
                words[3]=words[4]=words[5]="";
                words[6]="RETURN       CANCEL";
            }
            auto dp=[height=render_area.height](uint32_t v){return v*height/1080u;};
            const unsigned width=dp(800), left=render_area.width>=width?(render_area.width-width)/2:0u;
            unsigned rows_drawn=0;
            const unsigned count=page==6?native.count+2:page==7?5u:page==3?4u:page==0?8u:page==1?6u:page==5?5u:7u;
            const unsigned top=(1080u-(92u+72u*(count-2u)+78u))/2u;
            for (unsigned j=0; j<count; ++j) {
                const unsigned row=(j+1==count)?6u:((page==1||page==5)&&j+2==count)?5u:(j==6?7u:j);
                Eden::HudSnapshot line{};
                for (unsigned k=0;k<28 && words[row][k];++k) line.glyphs[k]=uint32_t(words[row][k]);
                line.loading=0xee000000u|row|(j+1<count && j==cursor+1?16u:0u)|(page==3?32u:0u)|((page==1||page==5)?64u:0u);
                const auto upper=top+(j?92u+(j-1)*72u:0u);
                const auto w=width,y=dp(upper),h=dp(upper+(row==0?92u:row==6?78u:72u))-y;
                const auto x=left;
                if (!w || !h || x + w > render_area.width || y + h > render_area.height) break;
                const VkRect2D scissor{{static_cast<int32_t>(x), static_cast<int32_t>(y)}, {w, h}};
                const VkViewport viewport{static_cast<float>(x), static_cast<float>(y),
"""),
    ("""                cmdbuf.Draw(4, 1, 0, 0);
                ++rows_drawn;
            }
            if (rows_drawn == Eden::SwitchMenu::kRows)
                Eden::SwitchMenu::RecordFullDraw(menu_ticket, menu_generation);
        }

        cmdbuf.EndRenderPass();
""", """                cmdbuf.Draw(4, 1, 0, 0);
                ++rows_drawn;
            }
            if (rows_drawn==count && (page!=6 || native.generation==menu_generation)) {
                // Palette rows reuse the existing 128-byte push constants and HUD pipeline.
                static constexpr uint32_t pixels[61][20]={{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973820u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3149647052u,3149642683u,3149642683u,3435973563u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973820u,3435973563u,3149642939u,3435973580u,3435973836u,3150761164u,3149642700u,3435973835u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3167538380u,3435973836u,3435973820u,3435973836u,3434925260u,3435973836u,3435973836u,3435973836u},
{3435973836u,2000080076u,2012116855u,2004252519u,3435906679u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3419196620u,2290365291u,3419131447u,1145324345u,3435902787u,3435973836u,2043399372u,2004370500u,3435973577u,3435973836u},
{3435973836u,286506172u,286331153u,286331153u,3434885936u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3419196620u,1145184846u,3149645346u,1145324583u,3435902754u,3435973836u,1223474380u,1109533218u,3435973577u,3435973836u},
{3435973836u,1350844u,0u,0u,3418756912u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3419196620u,1145324615u,2092745540u,2290649155u,3435908740u,3435973836u,1212795852u,1109533218u,3435973577u,3435973836u},
{3435973836u,228540u,286261248u,273u,3418848864u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3166489804u,1145324103u,1824241540u,1145325636u,3435907460u,3435973836u,676252620u,1948394018u,3435973820u,3435973836u},
{3435973836u,228540u,286261248u,1u,3149494641u,3166419899u,3150761147u,3434855611u,3149642700u,3167538107u,2612771771u,608453191u,2076954228u,1145324616u,3149642100u,3149647035u,679984059u,3827442210u,3434855355u,3435973836u},
{3435973836u,93131u,0u,0u,3435887073u,3435973836u,3434855372u,3419196620u,3435973836u,3435969740u,2630667468u,572662308u,2043398516u,1145324612u,3435974116u,3435969740u,680058060u,2485396002u,3150761164u,3435973836u},
{3435973836u,14796u,858984448u,70451u,2658791059u,2004327401u,2043464942u,3164530551u,2576841163u,4207724953u,2040428409u,572662306u,2411444596u,1145324612u,4008146808u,4008430574u,612951934u,2015642692u,3432478791u,3435973835u},
{3435973836u,6091u,2577272832u,3827859177u,572680167u,823202594u,309958531u,3347329297u,858854332u,533525299u,2201030929u,572662306u,2395786472u,1145324612u,608313992u,1111988610u,612508194u,608453700u,3072476194u,3435973820u},
{3435973836u,286332876u,2576953344u,3883396841u,1006u,369u,270608u,1913651200u,924u,398222096u,1929379840u,572662308u,1201598183u,1145324610u,1145324622u,1143499140u,1115964484u,1109673028u,1111770180u,3435973563u},
{3435973836u,286332860u,2658611201u,2523393774u,377u,17u,77824u,536870912u,1006u,398225200u,3875536896u,572662338u,608445000u,1145324612u,1145324622u,1143507428u,1122518084u,1145324612u,608453700u,3435973575u},
{3167538380u,286332060u,286261521u,855642385u,55u,257u,12561u,805306368u,375u,110950704u,1997537280u,572802114u,1145324612u,2219066436u,1145324583u,1143507432u,1115112516u,1145324612u,1145324612u,3435969682u},
{3167538380u,286261628u,17u,3858759680u,55u,0u,65809u,805306368u,103u,60619056u,1191182336u,572802114u,1145184802u,2183414852u,574899239u,1143246568u,1111958084u,1145324612u,574899268u,3435969650u},
{3435973836u,286339452u,286331153u,3876585472u,269553943u,286339856u,319885585u,268435472u,1114174u,32292400u,772800512u,572671010u,572662306u,1914839586u,572662308u,572685976u,572989986u,2183275042u,572662308u,3435969652u},
{3419196620u,2004321387u,858993732u,3910140211u,286331159u,856791393u,2036404531u,806424849u,17895737u,275634032u,1311768593u,2219345988u,1145324612u,3829679172u,1145324610u,1145208471u,1143882820u,3997451332u,1145324622u,3435907908u},
{3419196620u,2004305017u,860112759u,2570064691u,286470967u,856923795u,4025946931u,806424849u,17895739u,292277985u,1197473809u,2223540360u,2290649224u,3896805512u,1145324610u,1145212574u,2284291140u,4007938184u,1149535374u,3435907908u},
{3419196620u,2004321358u,1734751031u,3915461427u,322122550u,859019678u,2080060211u,1611731217u,286331161u,288995699u,1215303953u,1149798536u,2219057700u,2001242248u,2219066434u,1149402782u,2284287044u,3921102984u,1216906318u,3435973492u},
{3419196620u,2004318023u,3919167287u,3890710398u,322122547u,859007897u,1773875507u,2433814801u,286339862u,287230438u,2222002449u,3901261960u,2230220935u,1195935880u,2219066434u,2290372334u,2286216328u,4006496392u,2290648110u,3435969652u},
{3167538380u,2004318023u,2577000759u,2577301225u,858993459u,858995609u,966353203u,2433815347u,286470931u,856923110u,2229473553u,3897067656u,2222909310u,1313376392u,2223260740u,2290624750u,2286085256u,2394835080u,2290649160u,3435969764u},
{2629618892u,2004318018u,2576840246u,1765177753u,1664312115u,859007385u,381645107u,3004379955u,322122547u,858863971u,2222330129u,3897067656u,2219744187u,776505480u,1149798532u,2290631751u,2290279560u,2296662152u,1216907394u,3435969684u},
{3971796172u,2004318082u,1719105127u,387134310u,1634100787u,859007385u,381678387u,3054711603u,858993459u,858985267u,2222395667u,3897067656u,2286460092u,776505480u,1216907400u,2290649154u,2290251912u,1143113864u,1216907400u,3435973559u},
{2092747980u,2004318068u,1735882615u,993211238u,2472961587u,858994585u,918549299u,4128453427u,858993459u,858993459u,2286359347u,2655553672u,2284383163u,1317308552u,2290649224u,2290649224u,2290255944u,2290649224u,2223540360u,3435973577u},
{2076953804u,2004318084u,1717991287u,996356915u,3006686771u,858994623u,916452915u,4281545523u,858993459u,858993459u,2286826291u,3196618888u,2286480828u,1316259976u,2290649224u,2290649224u,2290370632u,2290649224u,3834153096u,3435973820u},
{1238093004u,2004318084u,862349175u,962671411u,3056809523u,858994335u,862650163u,4281545523u,858993462u,858993459u,2286826291u,3196356744u,2286190027u,2397341832u,2290649220u,2290648200u,2290624328u,2290648200u,3192424584u,3435973835u},
{667667660u,859063364u,858993459u,329331507u,4128453427u,858993151u,829161267u,4284560179u,858992954u,858992947u,2286379315u,3379857544u,2286062539u,2296678536u,2290649156u,2290648132u,2290624584u,2290631816u,3420735624u,3435973835u},
{415026380u,1714631475u,858993507u,919802163u,1714500451u,322122751u,859530801u,2942513971u,286339947u,288449841u,572809489u,3380888098u,572673739u,2006458914u,608445006u,572662404u,608315522u,1145337924u,3167633956u,3435973836u},
{3921464524u,2577002102u,2129587945u,4133906023u,1701209855u,1718615983u,4294702677u,3059045718u,1431764908u,1431662422u,862348629u,3420874339u,2288466379u,3956181128u,2290639703u,2290648199u,2290649224u,1216907128u,3418134340u,3435973836u},
{3435973836u,4294967273u,4294967295u,4294338159u,4284940287u,1728052426u,4291559414u,3489031935u,1432353740u,1718615039u,1718616054u,3434047334u,2004810443u,3167526638u,2666428015u,4008146814u,4008636030u,2022211230u,3435908254u,3435973836u},
{3150761164u,3435973836u,3435973836u,3435973836u,3435973836u,3435973820u,3435973836u,3435977389u,3132935372u,3435973836u,3435834076u,3435973836u,3435973836u,3419131084u,3435903948u,3435973836u,3435973836u,3434863820u,3435969484u,3435973836u},
{3435973836u,3149642683u,3149642683u,3166419899u,3433806779u,2863312348u,1459473354u,2862962005u,3435969739u,4207664332u,3210040661u,3434855354u,3153771468u,3435969467u,3150761163u,3149642683u,3149642683u,3167538107u,3435973819u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,1431698124u,3438630229u,3402409469u,1432014301u,2773833045u,3722304715u,3394612397u,3435969979u,3435973836u,3435973836u,3435973836u,3418082508u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,2863311533u,4294967295u,1431655882u,1609913845u,3433387349u,1431690444u,2773874005u,3435973852u,4116011724u,3150761181u,4294967290u,3668617898u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,4241280204u,1431655765u,1431655765u,1442471845u,1431655765u,1431655765u,1610590975u,4116010325u,4116706655u,1431655775u,2862964565u,1431655765u,1431655765u,3435974095u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,2899102924u,1431655765u,1431655765u,1432337573u,1431655765u,1431655765u,1437377877u,1398101333u,1431655733u,1431655253u,4116010325u,1431655765u,1431655765u,3435973834u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3721186508u,2863311581u,1431677644u,894656341u,1431655253u,1442557781u,1431527253u,1431655763u,1431655253u,2773832531u,3722291885u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973837u,3150761164u,1431677917u,1431655765u,1432024405u,1442622639u,1431698607u,1431698165u,1431655765u,3701822805u,3434855357u,3704409292u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,2857762012u,2863617530u,2863446703u,1433185740u,3722107611u,2864565450u,4289373690u,3452754607u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,2896538828u,3435900364u,3436039372u,2784812237u,3453799644u,3435908300u,3435973835u,3436039116u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3452751052u,3436039133u,3435973837u,3435973836u,3435973836u,3435973836u,3721190876u,3435973837u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3436039372u,3435973836u,3435973836u,3452751052u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u},
{3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u,3435973836u}};
                for(unsigned v=0;v<61;++v){
                    const auto x=left+dp(34), y=dp(top+17+v), w=dp(160), h=dp(top+18+v)-y;
                    if(!h||!w)continue;
                    Eden::HudSnapshot strip{};
                    strip.x=x;strip.y=y;strip.width=render_area.height;strip.loading=0xee000008u;
                    for(unsigned k=0;k<20;++k)strip.glyphs[k]=pixels[v][k];
                    const VkRect2D clip{{static_cast<int32_t>(x),static_cast<int32_t>(y)},{w,h}};
                    const VkViewport box{float(x),float(y),float(w),float(h),0,1};
                    cmdbuf.SetViewport(0,box);cmdbuf.SetScissor(0,clip);
                    cmdbuf.PushConstants(hud_pipeline_layout,VK_SHADER_STAGE_FRAGMENT_BIT,strip);
                    cmdbuf.Draw(4,1,0,0);
                }
                Eden::SwitchMenu::RecordFullDraw(menu_ticket,menu_generation);
            }

        }

        cmdbuf.EndRenderPass();
"""),
])
adapt('src/video_core/renderer_vulkan/vk_blit_screen.cpp', 'vulkan_blit_screen.cpp', [
    ('VkFormat current_swapchain_view_format) {',
     'VkFormat current_swapchain_view_format, bool draw_hud) {'),
    ('image_index, layers, framebuffers, layout, frame);',
     'image_index, layers, framebuffers, layout, frame, draw_hud ? &memory_allocator : nullptr);'),
])
shader_header = '#pragma once\n#include <cstdint>\n'
for stage in ('vert', 'frag'):
    binary = output / f'vulkan_hud.{stage}.spv'
    subprocess.run(['glslangValidator', '-V', '--target-env', 'vulkan1.0',
                    '-o', str(binary), str(port / f'vulkan_hud.{stage}')], check=True)
    subprocess.run(['spirv-val', '--target-env', 'vulkan1.0', str(binary)], check=True)
    data = binary.read_bytes()
    words = struct.unpack('<' + 'I' * (len(data) // 4), data)
    shader_header += f'inline constexpr uint32_t EDEN_HUD_{stage.upper()}_SPV[] = {{\n'
    shader_header += ','.join(hex(word) for word in words) + '\n};\n'
path = output / 'vulkan_hud_shaders.h'
if not path.exists() or path.read_text() != shader_header:
    path.write_text(shader_header)
# The allocator's budget is the driver's, and on the console it does not say what is available: the
# driver counts each allocation of graphics memory twice (as VRAM and as visible VRAM), so the budget
# of the 8 GiB heap is used up at 4 GiB, and it knows nothing of the pool the CPU shares. Eden asks
# for images and buffers within the budget and takes a refusal as final (its Commit paths do not:
# they ask again outside the budget). A large open-world game at 2x ended with "ran out of graphics
# memory" while the pool had 0.75 GiB in one block and 1.5 GiB free. An image or a buffer the budget
# refuses is asked for again outside it, as Commit does; the driver refuses when the pool has no
# room, and that is still the session's end.
allocator = (source / 'src/video_core/vulkan_common/vulkan_memory_allocator.cpp').read_text()
for call in ('vmaCreateImage(allocator, &ci, &alloc_ci, &handle, &allocation, &alloc_info)',
             'vmaCreateBuffer(allocator, &ci, &alloc_ci, &handle, &allocation, &alloc_info)',
             'vmaCreateBufferWithAlignment(allocator, &ci, &alloc_ci, min_alignment, &handle,\n'
             '                                           &allocation, &alloc_info)'):
    old = '    vk::Check(' + call + ');\n'
    if allocator.count(old) != 1:
        raise RuntimeError(f'Pinned Vulkan allocator changed: {call[:28]} is there {allocator.count(old)} times')
    allocator = allocator.replace(old, (
        '    VkResult created = CALL;\n'
        '    if (created != VK_SUCCESS) {\n'
        '        VmaAllocationCreateInfo outside_budget = alloc_ci;\n'
        '        outside_budget.flags &= ~static_cast<VmaAllocationCreateFlags>(VMA_ALLOCATION_CREATE_WITHIN_BUDGET_BIT);\n'
        '        created = AGAIN;\n'
        '        const auto times = ::Eden::Performance::outside_budget.fetch_add(1, std::memory_order_relaxed) + 1;\n'
        '        if ((times & (times - 1)) == 0)  // the 1st, 2nd, 4th, 8th ... time\n'
        '            std::fprintf(stderr, "[ProsperoEden] graphics memory: the allocator\'s budget refused %llu requests; "\n'
        '                         "asked again outside it (result %d): DETAIL\\n", static_cast<unsigned long long>(times), int(created),\n'
        '                         VALUES);\n'
        # Refused outside the budget too: the session ends here, and its log says what there was.
        '        if (created != VK_SUCCESS) {\n'
        '            VmaBudget held[VK_MAX_MEMORY_HEAPS]{};\n'
        '            vmaGetHeapBudgets(allocator, held);\n'
        '            unsigned long long blocks = 0, used = 0;\n'
        '            for (const VmaBudget& heap : held) {\n'
        '                blocks += heap.statistics.blockBytes;\n'
        '                used += heap.statistics.allocationBytes;\n'
        '            }\n'
        '            const auto free_block = ::Eden::Performance::graphics_memory_free.load(std::memory_order_relaxed);\n'
        '            std::fprintf(stderr, "[ProsperoEden] graphics memory: refused outside the budget too (result %d): the pool\'s "\n'
        '                         "largest free block is %llu MiB; the allocator holds %llu MiB in blocks, %llu MiB of it in use\\n",\n'
        '                         int(created), free_block ? free_block() >> 20 : 0ull, blocks >> 20, used >> 20);\n'
        '        }\n'
        '    }\n'
        '    vk::Check(created);\n'
        ).replace('CALL', call).replace('AGAIN', call.replace('&alloc_ci', '&outside_budget'))
        .replace('DETAIL', 'image %ux%ux%u, %u layers, %u levels, %u samples, format %d' if 'Image' in call
                 else 'buffer of %llu bytes, usage 0x%x')
        .replace('VALUES', 'ci.extent.width, ci.extent.height, ci.extent.depth, ci.arrayLayers, ci.mipLevels, '
                 'unsigned(ci.samples), int(ci.format)' if 'Image' in call
                 else 'static_cast<unsigned long long>(ci.size), unsigned(ci.usage)'))
# What the allocator holds in its blocks, for the FPS overlay (performance.h, graphics_memory_held):
# asked while there is an allocator, a sum of counters it keeps.
held_ctor = ('MemoryAllocator::MemoryAllocator(const Device &device_)\n', 'MemoryAllocator::~MemoryAllocator() = default;\n',
             '                    device_.GetPhysical().GetProperties().limits.bufferImageGranularity} {\n')
for anchor in held_ctor:
    if allocator.count(anchor) != 1:
        raise RuntimeError(f'Pinned Vulkan allocator changed: {anchor[:40]} is there {allocator.count(anchor)} times')
allocator = allocator.replace(held_ctor[0], (
    'namespace {\n'
    'std::atomic<VmaAllocator> overlay_allocator{nullptr};\n'
    'unsigned long long GraphicsMemoryHeld() {\n'
    '    const VmaAllocator allocator = overlay_allocator.load(std::memory_order_acquire);\n'
    '    if (allocator == nullptr) return 0;\n'
    '    VmaBudget held[VK_MAX_MEMORY_HEAPS]{};\n'
    '    vmaGetHeapBudgets(allocator, held);\n'
    '    unsigned long long blocks = 0;\n'
    '    for (const VmaBudget& heap : held) blocks += heap.statistics.blockBytes;\n'
    '    return blocks;\n'
    '}\n'
    '} // namespace\n\n') + held_ctor[0])
allocator = allocator.replace(held_ctor[2], held_ctor[2] + (
    '    overlay_allocator.store(allocator, std::memory_order_release);\n'
    '    ::Eden::Performance::graphics_memory_held.store(&GraphicsMemoryHeld, std::memory_order_release);\n'))
allocator = allocator.replace(held_ctor[1], (
    'MemoryAllocator::~MemoryAllocator() {\n'
    '    ::Eden::Performance::graphics_memory_held.store(nullptr, std::memory_order_release);\n'
    '    overlay_allocator.store(nullptr, std::memory_order_release);\n'
    '}\n'))
include = '#include "video_core/vulkan_common/vulkan_memory_allocator.h"\n'
if allocator.count(include) != 1:
    raise RuntimeError('Pinned Vulkan allocator changed: its own include')
allocator = allocator.replace(include, include + '#include <atomic>\n#include <cstdio>\n#include "performance.h"\n')
path = output / 'vulkan_memory_allocator.cpp'
if not path.exists() or path.read_text() != allocator:
    path.write_text(allocator)
adapt('src/video_core/vulkan_common/vulkan.h', 'include/video_core/vulkan_common/vulkan.h',
      [('#else\n#define VK_USE_PLATFORM_XLIB_KHR', '#elif defined(PS5_NATIVE)\n// Native display-plane presentation, no desktop window-system headers.\n#else\n#define VK_USE_PLATFORM_XLIB_KHR')])
adapt('src/video_core/vulkan_common/vulkan_instance.cpp', 'vulkan_instance.cpp', [
    ('namespace Vulkan {', 'extern "C" VKAPI_ATTR PFN_vkVoidFunction VKAPI_CALL vkGetInstanceProcAddr(VkInstance, const char*);\n\nnamespace Vulkan {'),
    ('    case Core::Frontend::WindowSystemType::Headless:', '    case Core::Frontend::WindowSystemType::PS5:\n        extensions.push_back(VK_KHR_DISPLAY_EXTENSION_NAME);\n        break;\n    case Core::Frontend::WindowSystemType::Headless:'),
    ('#else\n    case Core::Frontend::WindowSystemType::X11:', '#elif !defined(PS5_NATIVE)\n    case Core::Frontend::WindowSystemType::X11:'),
    ('''    if (!library.IsOpen()) {
        LOG_ERROR(Render_Vulkan, "Vulkan library not available");
        throw vk::Exception(VK_ERROR_INITIALIZATION_FAILED);
    }
    if (!library.GetSymbol("vkGetInstanceProcAddr", &dld.vkGetInstanceProcAddr)) {
        LOG_ERROR(Render_Vulkan, "vkGetInstanceProcAddr not present in Vulkan");
        throw vk::Exception(VK_ERROR_INITIALIZATION_FAILED);
    }''', '    (void)library;\n    dld.vkGetInstanceProcAddr = &::vkGetInstanceProcAddr;'),
])
adapt('src/video_core/vulkan_common/vulkan_library.cpp', 'vulkan_library.cpp', [
    ('#if defined(__ANDROID__) && defined(ARCHITECTURE_arm64)', '#if defined(PS5_NATIVE)\n    return std::make_shared<Common::DynamicLibrary>();\n#elif defined(__ANDROID__) && defined(ARCHITECTURE_arm64)'),
])
adapt('src/video_core/vulkan_common/vulkan_wrapper.h', 'include/video_core/vulkan_common/vulkan_wrapper.h', [
    ('#include <array>', '#include <array>\n#include <cstdio>\n#include "performance.h"'),
    ('return dld->vkQueueSubmit(queue,', 'auto timer = Eden::Performance::VulkanTimer(2);\n        return dld->vkQueueSubmit(queue,'),
    ('return dld->vkQueueSubmit2(queue,', 'auto timer = Eden::Performance::VulkanTimer(2);\n        return dld->vkQueueSubmit2(queue,'),
    ('return dld->vkWaitForFences(owner,', 'auto timer = Eden::Performance::VulkanTimer(3);\n        return dld->vkWaitForFences(owner,'),
    ('const VkResult result = dld->vkWaitSemaphores(owner,', 'auto timer = Eden::Performance::VulkanTimer(4);\n        const VkResult result = dld->vkWaitSemaphores(owner,'),
    ('return dld->vkDeviceWaitIdle(handle);', 'auto timer = Eden::Performance::VulkanTimer(5);\n        return dld->vkDeviceWaitIdle(handle);'),
    ('''inline void Check(VkResult result) {
    if (result != VK_SUCCESS) {
        throw Exception(result);''', '''inline void Check(VkResult result, const char* file = __builtin_FILE(),
                  int line = __builtin_LINE(), const char* operation = __builtin_FUNCTION()) {
    if (result != VK_SUCCESS) {
        std::fprintf(stderr, "[ProsperoEden] Vulkan failure: %s:%d (%s) VkResult=%d\\n",
                     file, line, operation, static_cast<int>(result));
        throw Exception(result);'''),
])
adapt('src/video_core/vulkan_common/vulkan_wrapper.cpp', 'vulkan_wrapper.cpp', [
    ('#include "video_core/vulkan_common/vulkan_wrapper.h"', '#include "video_core/vulkan_common/vulkan_wrapper.h"\n#include "performance.h"'),
    ('auto const result = dld->vkCreateGraphicsPipelines(', 'auto timer = Eden::Performance::VulkanTimer(0);\n    auto const result = dld->vkCreateGraphicsPipelines('),
    ('Check(dld->vkCreateComputePipelines(', 'auto timer = Eden::Performance::VulkanTimer(1);\n    Check(dld->vkCreateComputePipelines('),
])
download_source = (source / 'src/video_core/texture_cache/texture_cache.h').read_text()
download_begin = download_source.index('void TextureCache<P>::DownloadMemory(DAddr cpu_addr, size_t size)')
download_loop = download_source.index('    for (const ImageId image_id : images) {', download_begin)
download_prefix = download_source[download_begin:download_loop]
# Reuse DeleteImage's exact accounting to stop lookahead when its existing
# pressure policy changes. Fail on source drift rather than inventing a budget.
delete_begin = download_source.index('    if (image.HasScaled()) {', download_source.index('void TextureCache<P>::DeleteImage('))
delete_end = download_source.index('    const GPUVAddr gpu_addr', delete_begin)
reclaimed_bytes = download_source[delete_begin:delete_end].replace('total_used_memory -=', 'bytes +=')
gc_begin = download_source.index('void TextureCache<P>::RunGarbageCollector() {')
gc_end = download_source.index('\ntemplate <class P>', gc_begin)
gc_original = download_source[gc_begin:gc_end]
gc = gc_original
gc_setup = '''    const auto ReclaimedBytes = [&](const ImageBase& image) {
        u64 bytes = 0;
''' + reclaimed_bytes + '''        return bytes;
    };
''' + (port / 'vulkan_gc_downloads.inc').read_text()
for old, new in [
    ('    const auto Cleanup = [this, &num_iterations, &high_priority_mode, &aggressive_mode]',
     gc_setup + '\n    const auto Cleanup = [&, this]'),
    ('        if (must_download) {', '        if (must_download && !TakePrefetched(image_id, image)) {'),
    # Time the per-image drain Cleanup still takes for an image the prefetch could not batch.
    # One GPU pipeline wait per eviction, against one wait for a whole batch in the batched path:
    # this is the stall the prefetch exists to remove, so keep it visible.
    ('            image.DownloadMemory(map, copies);\n            runtime.Finish();\n'
     '            SwizzleImage(*gpu_memory, image.gpu_addr, image.info, copies, map.mapped_span, swizzle_data_buffer);',
     '            image.DownloadMemory(map, copies);\n'
     '            {\n'
     '                const ::Eden::Performance::Timer drain_timer(\n'
     '                    ::Eden::Performance::gc_unbatched_drain, 1);\n'
     '                runtime.Finish();\n'
     '            }\n'
     '            SwizzleImage(*gpu_memory, image.gpu_addr, image.info, copies, map.mapped_span, swizzle_data_buffer);'),
    ('(!high_priority_mode && must_download)) {', '(!DirtyEvictions() && must_download)) {'),
    ('    Configure(false);', '    Configure(false);\n    PrefetchDownloads();'),
    ('        Configure(true);', '        Configure(true);\n        PrefetchDownloads();'),
    # The eviction budget counts visits, not evictions: skipped images (decoding,
    # costly, or dirty images kept below the critical mark) burn it and stop the
    # scan, so kept images shield everything behind them. Count evictions; bound
    # the scan separately. gc_scan=upstream restores visit counting.
    ('    size_t num_iterations = 0;',
     '    size_t num_iterations = 0;\n    size_t num_scanned = 0;\n    constexpr size_t max_scanned = 8192;'),
    ('        if (num_iterations == 0) {\n            return true;\n        }\n        --num_iterations;',
     '        if (num_iterations == 0 || num_scanned >= max_scanned) {\n            return true;\n        }\n        ++num_scanned;\n        if (::Eden::Performance::gc_count_visits.load(std::memory_order_relaxed)) {\n            --num_iterations;\n        }'),
    ('        if ((!aggressive_mode && True(image.flags & ImageFlagBits::CostlyLoad)) || (!DirtyEvictions() && must_download)) {\n            return false;\n        }',
     '        if ((!aggressive_mode && True(image.flags & ImageFlagBits::CostlyLoad)) || (!DirtyEvictions() && must_download)) {\n            return false;\n        }\n        if (!::Eden::Performance::gc_count_visits.load(std::memory_order_relaxed)) {\n            --num_iterations;\n        }'),
    # The aggressive pass gets its own scan allowance: Configure resets the
    # eviction budget per pass, and the scan counter must reset with it, or a
    # first pass spent on skips would stillborn the second one. Runs after the
    # Configure(true) pair above, whose first line this matches.
    ('        Configure(true);',
     '        Configure(true);\n        num_scanned = 0;'),
]:
    if gc.count(old) != 1:
        raise RuntimeError(f'Pinned GC anchor changed: {old}')
    gc = gc.replace(old, new)
texture_costs = []
for signature, index in (
    ('RunGarbageCollector()', 13), ('DownloadMemory(DAddr cpu_addr, size_t size)', 14),
    ('PopAsyncFlushes()', 15),
):
    anchor = f'void TextureCache<P>::{signature} {{'
    scope = f'''
    std::optional<Eden::Performance::Timer> cost_timer;
    if constexpr (std::is_same_v<Runtime, Vulkan::TextureCacheRuntime>) {{
        if (Eden::Performance::vulkan_cost_enabled.load(std::memory_order_relaxed))
            cost_timer.emplace(Eden::Performance::vulkan_api[{index}]);
    }}
'''
    if index == 13:
        scope += '''    if constexpr (std::is_same_v<Runtime, Vulkan::TextureCacheRuntime>) {
        if ((cost_timer || Eden::Performance::texture_budget_log.load(std::memory_order_relaxed)) &&
            frame_tick % 300 == 0)
            std::printf("EDEN_VULKAN_TEXTURE_BUDGET frame=%llu usage=%llu expected=%llu critical=%llu "
                        "keep_dirty=%d memory_short=%d\\n",
                        static_cast<unsigned long long>(frame_tick),
                        static_cast<unsigned long long>(total_used_memory),
                        static_cast<unsigned long long>(expected_memory),
                        static_cast<unsigned long long>(critical_memory),
                        int(Eden::Performance::gc_keep_dirty.load(std::memory_order_relaxed)),
                        int(Eden::Performance::graphics_memory_short.load(std::memory_order_relaxed)));
    }
'''
    texture_costs.append((anchor, anchor + scope))
# Large textures re-upload only the block rows guest writes changed (headless/texture_partial.h).
VULKAN_CACHE = 'if constexpr (std::is_same_v<Runtime, Vulkan::TextureCacheRuntime>) {'
texture_partial = [
    # The page lists belong to this cache's images: a title started after another in the same
    # process (return to menu) must not see the previous cache's ImageId indices.
    ('    : runtime{runtime_}, device_memory{device_memory_} {\n',
     '    : runtime{runtime_}, device_memory{device_memory_} {\n'
     '    ' + VULKAN_CACHE + '\n'
     '        Eden::TexturePartial::images.clear();\n'
     '    }\n'),
    ('    ForEachImageInRegion(cpu_addr, size, [this](ImageId image_id, Image& image) {\n'
     '        if (True(image.flags & ImageFlagBits::CpuModified)) {\n'
     '            return;\n'
     '        }\n'
     '        image.flags |= ImageFlagBits::CpuModified;',
     '    ForEachImageInRegion(cpu_addr, size, [this, cpu_addr, size](ImageId image_id, Image& image) {\n'
     '        ' + VULKAN_CACHE + '\n'
     '            if (Eden::TexturePartial::Write(device_memory, image, image_id.index, cpu_addr, size)) {\n'
     '                return;\n'
     '            }\n'
     '        }\n'
     '        if (True(image.flags & ImageFlagBits::CpuModified)) {\n'
     '            return;\n'
     '        }\n'
     '        image.flags |= ImageFlagBits::CpuModified;'),
    ('    ASSERT(True(image.flags & ImageFlagBits::Tracked));\n'
     '    image.flags &= ~ImageFlagBits::Tracked;',
     '    ASSERT(True(image.flags & ImageFlagBits::Tracked));\n'
     '    ' + VULKAN_CACHE + '\n'
     '        Eden::TexturePartial::End(device_memory, image_id.index);\n'
     '    }\n'
     '    image.flags &= ~ImageFlagBits::Tracked;'),
    ('    if (invalidate) {\n'
     '        image.flags &= ~(ImageFlagBits::CpuModified | ImageFlagBits::GpuModified);',
     '    if (invalidate) {\n'
     '        ' + VULKAN_CACHE + '\n'
     '            Eden::TexturePartial::End(device_memory, image_id.index);\n'
     '        }\n'
     '        image.flags &= ~(ImageFlagBits::CpuModified | ImageFlagBits::GpuModified);'),
    ('    ASSERT_MSG(False(image.flags & ImageFlagBits::Tracked), "Image was not untracked");',
     '    ASSERT_MSG(False(image.flags & ImageFlagBits::Tracked), "Image was not untracked");\n'
     '    ' + VULKAN_CACHE + '\n'
     '        Eden::TexturePartial::images.erase(image_id.index);\n'
     '    }'),
    ('    if (False(image.flags & ImageFlagBits::CpuModified)) {\n'
     '        // Only upload modified images\n'
     '        return;\n'
     '    }\n',
     '    if (False(image.flags & ImageFlagBits::CpuModified)) {\n'
     '        // Only upload modified images\n'
     '        return;\n'
     '    }\n'
     '    ' + VULKAN_CACHE + '\n' + (port / 'texture_partial_refresh.inc').read_text() + '    }\n'),
]
adapt('src/video_core/texture_cache/texture_cache.h',
      'vulkan-cache/video_core/texture_cache/texture_cache.h', [
    ('namespace VideoCommon {', '#include "performance.h"\n#include "texture_partial.h"\n#include "image_pages.h"\n#include "astc_policy.h"\n#include "common/scope_exit.h"\nnamespace Vulkan { class TextureCacheRuntime; }\n\nnamespace VideoCommon {'),
    # An ASTC texture kept as BC3 is converted in the background in a busy frame only, and in
    # place on a light screen (headless/astc_policy.h). The frame is counted where the texture
    # cache ends its own.
    ('    if (True(image.flags & ImageFlagBits::AsynchronousDecode)) {\n        QueueAsyncDecode(image, image_id);\n        return;\n    }',
     '    if (True(image.flags & ImageFlagBits::AsynchronousDecode) && ::Eden::AstcPolicy::InBackground()) {\n        QueueAsyncDecode(image, image_id);\n        return;\n    }'),
    ('    TickAsyncDecode();\n    TickAsyncUnswizzle();', '    ::Eden::AstcPolicy::Frame();\n    TickAsyncDecode();\n    TickAsyncUnswizzle();'),
    # Every place an image is registered at is marked before the texture cache can find the
    # image there (headless/image_pages.h): the two inserts below are the only ones.
    ('        auto map_id =\n            slot_map_views.insert(image.gpu_addr, image.cpu_addr, image.guest_size_bytes, image_id);',
     '        ::Eden::ImagePages::Mark(image.cpu_addr, image.guest_size_bytes);\n'
     '        auto map_id =\n            slot_map_views.insert(image.gpu_addr, image.cpu_addr, image.guest_size_bytes, image_id);'),
    ('            auto map_id = slot_map_views.insert(gpu_addr, cpu_addr, size, image_id);',
     '            ::Eden::ImagePages::Mark(cpu_addr, size);\n'
     '            auto map_id = slot_map_views.insert(gpu_addr, cpu_addr, size, image_id);'),
    (download_prefix, download_prefix + (port / 'vulkan_download_batch.inc').read_text() + '\n'),
    (gc_original, gc),
    # RADV reports all Vulkan allocations, not just cached textures. A game's
    # measured ~1.9 GiB working set triggered dirty eviction at the old 1.6 GiB
    # threshold despite a 4 GiB budget. Retain 40% headroom; keep the original
    # critical threshold and minimum 1 GiB spacing. OpenGL remains unchanged.
    ('const s64 min_vacancy_expected = (6 * mem_threshold) / 10;',
     'const s64 min_vacancy_expected =\n            ((std::is_same_v<Runtime, Vulkan::TextureCacheRuntime> ? 4 : 6) * mem_threshold) / 10;'),
] + texture_partial + texture_costs)

adapt('src/video_core/texture_cache/util.cpp', 'texture_util.cpp', [
    ('#include <vector>', '#include <cstring>\n#include <vector>\n#include "texture_partial.h"'),
    ('} // namespace VideoCommon', (port / 'texture_rows.inc').read_text() + '\n} // namespace VideoCommon'),
])

# The four calls inside bind_geometry and the three inside bind_update. They sit in buffer_cache.h
# rather than in Configure, and both spend their time in SynchronizeBuffer's page walk over the
# memory tracker - once for the index buffer, once per enabled vertex buffer, once per per-stage
# segment, every draw, dirty or not. Which of the seven that is cannot be decided by reading it:
# the texture-buffer loop looked like the cost of bind and measured 2.8%.
adapt('src/video_core/buffer_cache/buffer_cache.h',
      'vulkan-cache/video_core/buffer_cache/buffer_cache.h', [
    ('#include "video_core/buffer_cache/buffer_cache_base.h"',
     '#include "video_core/buffer_cache/buffer_cache_base.h"\n#include "performance.h"'),
    ('void BufferCache<P>::BindHostGeometryBuffers(bool is_indexed) {',
     'void BufferCache<P>::BindHostGeometryBuffers(bool is_indexed) {\n'
     '    long long since_geo = ::Eden::Performance::MarkStart();'),
    ('    BindHostVertexBuffers();\n'
     '    BindHostTransformFeedbackBuffers();\n'
     '    if (current_draw_indirect) {\n'
     '        BindHostDrawIndirectBuffers();\n'
     '    }\n'
     '}',
     '    ::Eden::Performance::Mark(::Eden::Performance::geo_index, since_geo);\n'
     '    BindHostVertexBuffers();\n'
     '    ::Eden::Performance::Mark(::Eden::Performance::geo_vertex, since_geo);\n'
     '    BindHostTransformFeedbackBuffers();\n'
     '    ::Eden::Performance::Mark(::Eden::Performance::geo_xf, since_geo);\n'
     '    if (current_draw_indirect) {\n'
     '        BindHostDrawIndirectBuffers();\n'
     '    }\n'
     '    ::Eden::Performance::Mark(::Eden::Performance::geo_indirect, since_geo);\n'
     '}'),
    ('void BufferCache<P>::DoUpdateGraphicsBuffers(bool is_indexed) {',
     'void BufferCache<P>::DoUpdateGraphicsBuffers(bool is_indexed) {\n'
     '    long long since_upd = ::Eden::Performance::MarkStart();'),
    ('        UpdateTransformFeedbackBuffers();\n'
     '        for (size_t stage = 0; stage < NUM_STAGES; ++stage) {\n'
     '            UpdateUniformBuffers(stage);\n'
     '            UpdateStorageBuffers(stage);\n'
     '            UpdateTextureBuffers(stage);\n'
     '        }\n'
     '        if (current_draw_indirect) {\n'
     '            UpdateDrawIndirect();\n'
     '        }',
     '        UpdateTransformFeedbackBuffers();\n'
     '        ::Eden::Performance::Mark(::Eden::Performance::upd_state, since_upd);\n'
     '        for (size_t stage = 0; stage < NUM_STAGES; ++stage) {\n'
     '            UpdateUniformBuffers(stage);\n'
     '            UpdateStorageBuffers(stage);\n'
     '            UpdateTextureBuffers(stage);\n'
     '        }\n'
     '        ::Eden::Performance::Mark(::Eden::Performance::upd_stage, since_upd);\n'
     '        if (current_draw_indirect) {\n'
     '            UpdateDrawIndirect();\n'
     '        }\n'
     '        ::Eden::Performance::Mark(::Eden::Performance::upd_indirect, since_upd);'),
])

# These costs sit outside vkCreateGraphicsPipelines: guest shader translation,
# worker readiness, and background serialization can block different threads.
# The six phases inside Configure. draw_config is all of Configure but SetEngine's two pointer
# assignments, and ConfigureImpl is ~210 lines; without these the 2.78 us a draw spends
# configuring arrives as one number with nothing to aim at. One running clock, marked at the
# boundaries the source already has.
configure_phases = [
    ('bool GraphicsPipeline::ConfigureImpl(bool is_indexed) {',
     'bool GraphicsPipeline::ConfigureImpl(bool is_indexed) {\n'
     '    long long since = ::Eden::Performance::MarkStart();'),
    ('    buffer_cache.SetUniformBuffersState(enabled_uniform_buffer_masks, &uniform_buffer_sizes);',
     '    buffer_cache.SetUniformBuffersState(enabled_uniform_buffer_masks, &uniform_buffer_sizes);\n'
     '    // Sampler and image tables synced, uniform-buffer state set.\n'
     '    ::Eden::Performance::Mark(::Eden::Performance::cfg_sync, since);'),
    ('    texture_cache.FillImageViews(std::span(views.data(), views.size()), false, Spec::has_images);',
     '    texture_cache.FillImageViews(std::span(views.data(), views.size()), false, Spec::has_images);\n'
     '    // Every texture handle read out of guest memory, every sampler and view filled.\n'
     '    ::Eden::Performance::Mark(::Eden::Performance::cfg_read, since);\n'
     '    long long since_bind = ::Eden::Performance::MarkStart();'),
    ('    if (regs.transform_feedback_enabled != 0) {',
     '    // The texture-buffer loop over every enabled stage.\n'
     '    ::Eden::Performance::Mark(::Eden::Performance::bind_tbo, since_bind);\n'
     '    if (regs.transform_feedback_enabled != 0) {'),
    ('    buffer_cache.UpdateGraphicsBuffers(is_indexed);',
     '    buffer_cache.UpdateGraphicsBuffers(is_indexed);\n'
     '    // Index, vertex, transform-feedback and per-stage buffer updates done.\n'
     '    ::Eden::Performance::Mark(::Eden::Performance::bind_update, since_bind);'),
    ('    buffer_cache.BindHostGeometryBuffers(is_indexed);',
     '    buffer_cache.BindHostGeometryBuffers(is_indexed);\n'
     '    // Storage, texture and geometry buffers bound.\n'
     '    ::Eden::Performance::Mark(::Eden::Performance::bind_geometry, since_bind);\n'
     '    ::Eden::Performance::Mark(::Eden::Performance::cfg_bind, since);'),
    ('    texture_cache.UpdateRenderTargets(false);',
     '    // Descriptor queue acquired, image descriptors pushed, uploads barriered.\n'
     '    ::Eden::Performance::Mark(::Eden::Performance::cfg_desc, since);\n'
     '    texture_cache.UpdateRenderTargets(false);'),
    ('    if (IsBuilt() && !pipeline) {',
     '    // Render targets current, feedback loops checked.\n'
     '    ::Eden::Performance::Mark(::Eden::Performance::cfg_rt, since);\n'
     '    if (IsBuilt() && !pipeline) {'),
    ('    return ConfigureDraw(rescaling, render_area);',
     '    // Compare the descriptor payload against last draw\'s and record the bindings.\n'
     '    const bool configured = ConfigureDraw(rescaling, render_area);\n'
     '    ::Eden::Performance::Mark(::Eden::Performance::cfg_draw, since);\n'
     '    return configured;'),
]
for name in ('vk_graphics_pipeline', 'vk_compute_pipeline'):
    anchors = [
        ('#include <algorithm>', '#include <algorithm>\n#include "performance.h"'),
        ('            std::unique_lock lock{build_mutex};',
         '            auto timer = Eden::Performance::VulkanTimer(16);\n            std::unique_lock lock{build_mutex};'),
    ]
    if name == 'vk_graphics_pipeline':
        anchors += configure_phases
    adapt(f'src/video_core/renderer_vulkan/{name}.cpp', name + '_cost.cpp', anchors)
shader_costs = [
    ('#include <algorithm>', '#include <algorithm>\n#include <cstdio>\n#include <set>\n#include <unordered_set>\n'
     '#include "performance.h"\n#include "dev_vulkan.h"\n#include "diagnostics.h"'),
    # Development crash probes: report each pipeline's first use (stage hashes) to klog,
    # which survives a GPU fault that kills the title.
    ('    current_pipeline = pipeline.get();\n    return BuiltPipeline(current_pipeline);\n}',
     '    current_pipeline = pipeline.get();\n'
     '    if (::Eden::DevVulkan::trace_pipelines) {\n'
     '        static std::unordered_set<const void*> traced;\n'
     '        if (traced.insert(current_pipeline).second) {\n'
     '            const auto& h = graphics_key.unique_hashes;\n'
     '            char text[256];\n'
     '            std::snprintf(text, sizeof(text), "G%zu p=%p new=%d va=%llx vb=%llx tc=%llx te=%llx gs=%llx fs=%llx",\n'
     '                          traced.size(), (const void*)current_pipeline, int(is_new), (unsigned long long)h[0], (unsigned long long)h[1],\n'
     '                          (unsigned long long)h[2], (unsigned long long)h[3], (unsigned long long)h[4],\n'
     '                          (unsigned long long)h[5]);\n'
     '            ::Eden::Report("pipeline", text);\n'
     '            LOG_INFO(Render_Vulkan, "EDEN_PIPELINE_FIRST_USE {}", text);\n'
     '        }\n'
     '    }\n'
     '    return BuiltPipeline(current_pipeline);\n}'),
    ('    if (!is_new) {\n        return pipeline.get();\n    }\n    pipeline = CreateComputePipeline(key, shader);\n    return pipeline.get();\n}',
     '    if (is_new) {\n'
     '        pipeline = CreateComputePipeline(key, shader);\n'
     '    }\n'
     '    if (::Eden::DevVulkan::trace_pipelines && pipeline) {\n'
     '        static std::unordered_set<const void*> traced;\n'
     '        if (traced.insert(pipeline.get()).second) {\n'
     '            char text[160];\n'
     '            std::snprintf(text, sizeof(text), "C%zu p=%p new=%d cs=%llx shared=%u wg=%u,%u,%u", traced.size(),\n'
     '                          (const void*)pipeline.get(), int(is_new), (unsigned long long)key.unique_hash, unsigned(key.shared_memory_size),\n'
     '                          unsigned(key.workgroup_size[0]), unsigned(key.workgroup_size[1]),\n'
     '                          unsigned(key.workgroup_size[2]));\n'
     '            ::Eden::Report("pipeline", text);\n'
     '            LOG_INFO(Render_Vulkan, "EDEN_PIPELINE_FIRST_USE {}", text);\n'
     '        }\n'
     '    }\n'
     '    return pipeline.get();\n}'),
    ('std::unique_ptr<GraphicsPipeline> PipelineCache::CreateGraphicsPipeline() {',
     'std::unique_ptr<GraphicsPipeline> PipelineCache::CreateGraphicsPipeline() {\n    auto timer = Eden::Performance::VulkanTimer(17);'),
    ('    const ComputePipelineCacheKey& key, const ShaderInfo* shader) {',
     '    const ComputePipelineCacheKey& key, const ShaderInfo* shader) {\n    auto timer = Eden::Performance::VulkanTimer(17);'),
    ('                                                 u32 cache_version) try {',
     '                                                 u32 cache_version) try {\n    auto timer = Eden::Performance::VulkanTimer(18);'),
    ('}\n\nPipelineCache::~PipelineCache()',
     '    if (Eden::Performance::vulkan_cost_enabled.load(std::memory_order_relaxed))\n'
     '        std::printf("EDEN_VULKAN_DYNAMIC blend=%u enables=%u vertex=%u\\n",\n'
     '                    unsigned(dynamic_features.has_extended_dynamic_state_3_blend),\n'
     '                    unsigned(dynamic_features.has_extended_dynamic_state_3_enables),\n'
     '                    unsigned(dynamic_features.has_dynamic_vertex_input));\n'
     '}\n\nPipelineCache::~PipelineCache()'),
    # Static vertex input (no attribute) for pipelines whose vertex shader reads no vertex attribute
    # (dev_vulkan.h static_vertex_input): with VK_EXT_vertex_input_dynamic_state the console's
    # driver drew them wrong (a full-screen triangle from the vertex index covering a game's
    # cutscenes with a flat colour). Building a pipeline records whether its vertex shader reads
    # attributes; the static key has no attribute, so the disk cache keeps loading it.
    ('#include "video_core/engines/maxwell_3d.h"',
     '#include "video_core/engines/maxwell_3d.h"\n#include "video_core/dirty_flags.h"\n'
     '#include <atomic>\n#include <mutex>\n#include <set>\n#include <unordered_set>\n'
     '#include "video_core/renderer_vulkan/vk_state_tracker.h"'),
    ('GraphicsPipeline* PipelineCache::CurrentGraphicsPipeline() {',
     """namespace {
std::mutex eden_attributeless_mutex;
using EdenVertexIdentity = std::array<u64, 2>;
std::set<EdenVertexIdentity> eden_attributeless_vertex;
std::atomic<u32> eden_attributeless_generation{0};
bool eden_static_vertex_input_bound = false;

void EdenRecordAttributeless(EdenVertexIdentity vertex_hash, const Shader::Info& info) {
    for (size_t index = 0; index < Shader::IR::NUM_GENERICS; ++index) {
        if (info.loads.Generic(index)) {
            return;
        }
    }
    std::scoped_lock lock{eden_attributeless_mutex};
    if (eden_attributeless_vertex.insert(vertex_hash).second) {
        eden_attributeless_generation.fetch_add(1, std::memory_order_release);
    }
}

// GPU thread: whether the vertex shader reads no attribute, as far as built pipelines tell.
bool EdenAttributeless(EdenVertexIdentity vertex_hash) {
    static EdenVertexIdentity last_hash{};
    static u32 last_generation = ~0u;
    static bool last_result = false;
    const u32 generation = eden_attributeless_generation.load(std::memory_order_acquire);
    if (vertex_hash != last_hash || generation != last_generation) {
        std::scoped_lock lock{eden_attributeless_mutex};
        last_hash = vertex_hash;
        last_generation = generation;
        last_result = eden_attributeless_vertex.contains(vertex_hash);
    }
    return last_result;
}

// A static key without attributes (what the loader takes back from the disk cache).
bool EdenAttributelessStaticKey(const FixedPipelineState& state) {
    return state.dynamic_vertex_input == 0 &&
           std::ranges::none_of(state.attributes,
                                [](const auto& attribute) { return attribute.raw != 0; });
}
} // Anonymous namespace

GraphicsPipeline* PipelineCache::CurrentGraphicsPipeline() {"""),
    ('    graphics_key.state.Refresh(*maxwell3d, dynamic_features);\n',
     """    graphics_key.state.Refresh(*maxwell3d, dynamic_features);
    const bool static_vertex_input = graphics_key.state.dynamic_vertex_input != 0 &&
                                     ::Eden::DevVulkan::static_vertex_input &&
                                     EdenAttributeless({graphics_key.unique_hashes[0], graphics_key.unique_hashes[1]});
    if (static_vertex_input) {
        // Instance-rate streams as the registers set them (with every stream per vertex the
        // driver drew these wrong too); no attribute, so the key does not depend on what the
        // registers hold for attributes the shader does not read.
        const auto& regs = maxwell3d->regs;
        graphics_key.state.dynamic_vertex_input.Assign(0);
        graphics_key.state.enabled_divisors = 0;
        graphics_key.state.attributes = {};
        graphics_key.state.binding_divisors = {};
        for (size_t index = 0; index < Maxwell::NumVertexArrays; ++index) {
            const bool is_enabled = regs.vertex_stream_instances.IsInstancingEnabled(index);
            graphics_key.state.binding_divisors[index] =
                is_enabled ? regs.vertex_streams[index].frequency : 0;
            graphics_key.state.enabled_divisors |= (is_enabled ? u64{1} : 0) << index;
        }
        // The union's attribute_types now holds divisors: the next dynamic draw recomputes them
        // and sets its vertex input again (a static pipeline replaced it).
        maxwell3d->dirty.flags[Dirty::VertexInput] = true;
    }
    if (static_vertex_input && !eden_static_vertex_input_bound) {
        // Rebind the vertex buffers with their strides, dynamic state of the static pipeline.
        auto& flags = maxwell3d->dirty.flags;
        flags[VideoCommon::Dirty::VertexBuffers] = true;
        for (size_t index = 0; index < Maxwell::NumVertexArrays; ++index) {
            flags[VideoCommon::Dirty::VertexBuffer0 + index] = true;
        }
    }
    eden_static_vertex_input_bound = static_vertex_input;
"""),
    ('            (key.state.dynamic_vertex_input != 0) !=\n                dynamic_features.has_dynamic_vertex_input) {',
     '            ((key.state.dynamic_vertex_input != 0) !=\n'
     '                 dynamic_features.has_dynamic_vertex_input &&\n'
     '             !(dynamic_features.has_dynamic_vertex_input &&\n'
     '               ::Eden::DevVulkan::static_vertex_input &&\n'
     '               EdenAttributelessStaticKey(key.state)))) {'),
    ('    std::array<const Shader::Info*, Maxwell::MaxShaderStage> infos{};\n',
     '    if (uses_vertex_b) {\n'
     '        EdenRecordAttributeless({key.unique_hashes[0], key.unique_hashes[1]}, programs[1].info);\n'
     '    }\n'
     '    std::array<const Shader::Info*, Maxwell::MaxShaderStage> infos{};\n'),
]
# Time both graphics and compute preparation, without modifying the compiler or
# reading guest state on another thread. These intervals overlap shader_prepare.
shader_source = (source / 'src/video_core/renderer_vulkan/vk_pipeline_cache.cpp').read_text()
for expression, index, count in (
    ('main_pools.ReleaseContents()', 19, 2),
    ('TranslateProgram(pools.inst, pools.block, env, cfg, host_info)', 21, 3),
    ('EmitSPIRV(profile, runtime_info, program, binding)', 22, 1),
    ('EmitSPIRV(profile, program)', 22, 1),
    ('BuildShader(device, code)', 23, 2),
):
    if shader_source.count(expression) != count:
        raise RuntimeError(f'Shader cost anchor changed: {expression}')
    shader_source = shader_source.replace(expression,
        f'([&] {{ auto cost = Eden::Performance::VulkanTimer({index}); '
        f'return {expression}; }}())')
for statement in (
    'Shader::Maxwell::Flow::CFG cfg(env, pools.flow_block, cfg_offset, index == 0);',
    'Shader::Maxwell::Flow::CFG cfg{env, pools.flow_block, env.StartAddress()};',
):
    expected = 2 if 'cfg_offset' in statement else 1  # graphics exception dump too
    if shader_source.count(statement) != expected:
        raise RuntimeError(f'Shader CFG anchor changed: {statement}')
    shader_source = shader_source.replace(statement,
        'auto cfg_cost = Eden::Performance::VulkanTimer(20);\n        ' + statement +
        '\n        cfg_cost.reset();')
for old, new in shader_costs:
    if shader_source.count(old) != 1:
        raise RuntimeError(f'Shader pipeline anchor changed: {old[:60]}')
    shader_source = shader_source.replace(old, new)
# The driver's pipeline cache file (vulkan_pipelines.bin). Eden rewrote it in place: opening it
# emptied it, and a large game's cache takes seconds to write, so a session that ended during the
# write (the ten-second limit on leaving a game, a crash, rest mode) left it empty or cut off, and
# every pipeline was compiled again at the next start (#170). It is now written beside the old
# file and renamed over it once whole, and leaving a game rewrites it only when pipelines were
# added since it was last written.
# The anchors include the timer the cost patches above add to the function.
pipeline_cache_writes = [
    ('PipelineCache::~PipelineCache() {\n'
     '    if (use_vulkan_pipeline_cache && !vulkan_pipeline_cache_filename.empty()) {\n'
     '        SerializeVulkanPipelineCache(vulkan_pipeline_cache_filename, vulkan_pipeline_cache,\n'
     '                                     CACHE_VERSION);\n'
     '    }\n'
     '}\n',
     'PipelineCache::~PipelineCache() {\n'
     '    if (use_vulkan_pipeline_cache && !vulkan_pipeline_cache_filename.empty()) {\n'
     '        // A flush still being written would race this one for the same file.\n'
     '        serialization_thread.WaitForRequests();\n'
     '        // Written after the game loaded and at each flush: with no pipeline added since,\n'
     '        // the file already holds everything, and writing it again only delays leaving.\n'
     '        const bool written = last_flush.time_since_epoch().count() != 0;\n'
     '        if (!written || pipelines_since_flush != 0) {\n'
     '            SerializeVulkanPipelineCache(vulkan_pipeline_cache_filename, vulkan_pipeline_cache,\n'
     '                                         CACHE_VERSION);\n'
     '        }\n'
     '    }\n'
     '}\n'),
    ('''void PipelineCache::SerializeVulkanPipelineCache(const std::filesystem::path& filename,
                                                 const vk::PipelineCache& pipeline_cache,
                                                 u32 cache_version) try {
    auto timer = Eden::Performance::VulkanTimer(18);
    std::ofstream file(filename, std::ios::binary);
    file.exceptions(std::ifstream::failbit);
    if (!file.is_open()) {
        LOG_ERROR(Common_Filesystem, "Failed to open Vulkan driver pipeline cache file {}",
                  Common::FS::PathToUTF8String(filename));
        return;
    }
    file.write(VULKAN_CACHE_MAGIC_NUMBER.data(), VULKAN_CACHE_MAGIC_NUMBER.size())
        .write(reinterpret_cast<const char*>(&cache_version), sizeof(cache_version));

    size_t cache_size = 0;
    std::vector<char> cache_data;
    if (pipeline_cache) {
        pipeline_cache.Read(&cache_size, nullptr);
        cache_data.resize(cache_size);
        pipeline_cache.Read(&cache_size, cache_data.data());
    }
    file.write(cache_data.data(), cache_size);

    LOG_INFO(Render_Vulkan, "Vulkan driver pipelines cached at: {}",
             Common::FS::PathToUTF8String(filename));

} catch (const std::ios_base::failure& e) {
    LOG_ERROR(Common_Filesystem, "{}", e.what());
    if (!Common::FS::RemoveFile(filename)) {
        LOG_ERROR(Common_Filesystem, "Failed to delete Vulkan driver pipeline cache file {}",
                  Common::FS::PathToUTF8String(filename));
    }
}
''',
'''void PipelineCache::SerializeVulkanPipelineCache(const std::filesystem::path& filename,
                                                 const vk::PipelineCache& pipeline_cache,
                                                 u32 cache_version) {
    auto timer = Eden::Performance::VulkanTimer(18);  // as the port times the write it replaces
    // Written whole beside the cache, then renamed over it: until the rename the previous cache
    // stays as it was, and a write that fails or is cut short leaves it alone.
    auto partial = filename;
    partial += ".part";
    std::error_code error;
    try {
        size_t cache_size = 0;
        std::vector<char> cache_data;
        if (pipeline_cache) {
            pipeline_cache.Read(&cache_size, nullptr);
            cache_data.resize(cache_size);
            pipeline_cache.Read(&cache_size, cache_data.data());
        }
        {
            std::ofstream file(partial, std::ios::binary | std::ios::trunc);
            if (!file.is_open()) {
                LOG_ERROR(Common_Filesystem, "Failed to open Vulkan driver pipeline cache file {}",
                          Common::FS::PathToUTF8String(partial));
                return;
            }
            file.exceptions(std::ofstream::failbit | std::ofstream::badbit);
            file.write(VULKAN_CACHE_MAGIC_NUMBER.data(), VULKAN_CACHE_MAGIC_NUMBER.size())
                .write(reinterpret_cast<const char*>(&cache_version), sizeof(cache_version))
                .write(cache_data.data(), static_cast<std::streamsize>(cache_size));
            file.flush();
        }
        std::filesystem::rename(partial, filename, error);
        if (error) {
            LOG_ERROR(Common_Filesystem, "Failed to replace Vulkan driver pipeline cache file {}: {}",
                      Common::FS::PathToUTF8String(filename), error.message());
            std::filesystem::remove(partial, error);
            return;
        }
        LOG_INFO(Render_Vulkan, "Vulkan driver pipelines cached at: {}",
                 Common::FS::PathToUTF8String(filename));
    } catch (const std::ios_base::failure& e) {
        LOG_ERROR(Common_Filesystem, "{}", e.what());
        std::filesystem::remove(partial, error);
    } catch (const std::bad_alloc&) {
        // A copy of a large cache did not fit in memory: keep the one on disk.
        LOG_ERROR(Render_Vulkan, "No memory to copy the Vulkan driver pipeline cache; kept the previous file");
        std::filesystem::remove(partial, error);
    }
}
'''),
]
for old, new in pipeline_cache_writes:
    if shader_source.count(old) != 1:
        raise RuntimeError(f'Pipeline cache write anchor changed: {old[:60]}')
    shader_source = shader_source.replace(old, new)
shader_output = output / 'vk_pipeline_cache_cost.cpp'
if not shader_output.exists() or shader_output.read_text() != shader_source:
    shader_output.write_text(shader_source)

# Scope only the existing synchronous operations; never alter their ordering.
# Report these caller costs separately from the overlapping API totals.
import re
# Development GPU fault probes (dev_vulkan.h): multi-range storage buffers are
# the one path that binds sparse ranges of the console's device memory.
probes = {
    'vk_multi_range_buffer': [
        ('#include <algorithm>', '#include <algorithm>\n#include <cstdio>\n#include "dev_vulkan.h"\n#include "diagnostics.h"'),
        ('    if (bind_result != VK_SUCCESS) {\n        return SparseBuffer{};\n    }',
         '    if (bind_result != VK_SUCCESS) {\n'
         '        if (::Eden::DevVulkan::trace_pipelines) ::Eden::Report("multirange", "sparse bind failed");\n'
         '        return SparseBuffer{};\n    }'),
        ('    retired.push_back(Retired{',
         '    if (::Eden::DevVulkan::trace_pipelines) {\n'
         '        static unsigned retires = 0;\n'
         '        if (++retires <= 64) {\n'
         '            char text[96];\n'
         '            std::snprintf(text, sizeof(text), "retire #%u sparse=%d tick=%llu", retires,\n'
         '                          int(bool(entry.sparse_handle)), (unsigned long long)scheduler.CurrentTick());\n'
         '            ::Eden::Report("multirange", text);\n'
         '        }\n'
         '    }\n'
         '    retired.push_back(Retired{'),
        ('    entries.emplace(key, std::move(entry));',
         '    if (::Eden::DevVulkan::trace_pipelines) {\n'
         '        static unsigned created = 0;\n'
         '        if (++created <= 256) {\n'
         '            char text[192];\n'
         '            std::snprintf(text, sizeof(text), "new #%u key=%llx total=%llu sources=%zu sparse=%d addr=%llx",\n'
         '                          created, (unsigned long long)key, (unsigned long long)total, sources.size(),\n'
         '                          int(bool(entry.sparse_handle)), (unsigned long long)entry.address);\n'
         '            ::Eden::Report("multirange", text);\n'
         '        }\n'
         '    }\n'
         '    entries.emplace(key, std::move(entry));'),
    ],
    'vk_buffer_cache': [
        ('#include <algorithm>', '#include <algorithm>\n#include "dev_vulkan.h"'),
        ('bool BufferCacheRuntime::BindMultiRangeStorageBuffer(u64 key, bool is_written) {\n',
         'bool BufferCacheRuntime::BindMultiRangeStorageBuffer(u64 key, bool is_written) {\n'
         '    if (::Eden::DevVulkan::disable_multi_range) {\n        return false;\n    }\n'),
    ],
    # With custom border colours off (the console default), report which clamp-to-border
    # samplers ask for a colour the three standard ones cannot give exactly.
    'vk_texture_cache': [
        ('#include <algorithm>', '#include <algorithm>\n#include <cstdio>\n#include "dev_vulkan.h"\n#include "diagnostics.h"'),
        ('    has_custom_border_colors = samples_border && device.IsCustomBorderColorUsable();',
         '    if (::Eden::DevVulkan::trace_pipelines && samples_border) {\n'
         '        static std::vector<std::array<float, 4>> reported;\n'
         '        const auto report = [](const std::array<float, 4>& c, const char* kind) {\n'
         '            if (c == std::array<float, 4>{0, 0, 0, 0} || c == std::array<float, 4>{0, 0, 0, 1} ||\n'
         '                c == std::array<float, 4>{1, 1, 1, 1} || reported.size() >= 32 ||\n'
         '                std::find(reported.begin(), reported.end(), c) != reported.end()) return;\n'
         '            reported.push_back(c);\n'
         '            char text[128];\n'
         '            std::snprintf(text, sizeof(text), "non-standard %s border %g %g %g %g", kind, c[0], c[1],\n'
         '                          c[2], c[3]);\n'
         '            ::Eden::Report("sampler", text);\n'
         '        };\n'
         '        report(border_color, "linear");\n'
         '        if (tsc.srgb_conversion) report(srgb_border_color, "srgb");\n'
         '    }\n'
         '    has_custom_border_colors = samples_border && device.IsCustomBorderColorUsable();'),
    ],
}
for name, index, expected in (
    ('vk_fence_manager', 6, 1), ('vk_buffer_cache', 7, 3),
    ('vk_texture_cache', 8, 1), ('vk_swapchain', 9, 6),
    ('vk_descriptor_buffer', 10, 2), ('vk_multi_range_buffer', 11, 1),
    ('vk_compute_pass', 12, 1),
):
    relative = f'src/video_core/renderer_vulkan/{name}.cpp'
    destination = 'vulkan_swapchain.cpp' if name == 'vk_swapchain' else name + '_cost.cpp'
    # Preserve the earlier swapchain error-recovery adaptation.
    path = output / destination
    text = path.read_text() if name == 'vk_swapchain' else (source / relative).read_text()
    pattern = r'(?m)^( +)(scheduler\.(?:Wait|Finish)\([^\n]*\);)$'
    matches = list(re.finditer(pattern, text))
    if len(matches) != expected:
        raise RuntimeError(f'Wait-site anchors changed: {name}: {len(matches)} != {expected}')
    text = re.sub(pattern, lambda m: m[1] + '{ auto timer = Eden::Performance::VulkanTimer('
                  + str(index) + '); ' + m[2] + ' }', text)
    if name == 'vk_compute_pass':
        # ASTC decode has no CPU consumer. Its existing image barrier orders
        # later shaders, and staging/descriptor reuse is protected by ticks.
        text = text.replace('VulkanTimer(12); scheduler.Finish();',
                            'VulkanTimer(12); scheduler.Flush();')
    for probe_old, probe_new in probes.get(name, []):
        if text.count(probe_old) != 1:
            raise RuntimeError(f'Probe anchor changed: {name}: {probe_old[:60]}')
        text = text.replace(probe_old, probe_new)
    text = '#include "performance.h"\n' + text
    if not path.exists() or path.read_text() != text:
        path.write_text(text)
# Eden loads these shaders when the renderer starts, whether frames are to be generated or not:
# the reasons are only written when the setting is on, or every session without the user's
# Lossless.dll would say so.
adapt('src/video_core/renderer_vulkan/present/lsfg_shaders.cpp', 'vulkan_lsfg_shaders.cpp', [
    ('#include "video_core/vulkan_common/vulkan_device.h"',
     '#include <string>\n#include "common/settings.h"\n#include "video_core/vulkan_common/vulkan_device.h"\n#include "diagnostics.h"'),
    ("""    if (!device.IsVulkanMemoryModelSupported() || !device.HasNullDescriptor() ||
        !device.IsFloat16Supported()) {
        return;
    }""",
     """    const bool wanted = Settings::values.frame_gen.GetValue();
    if (!device.IsVulkanMemoryModelSupported() || !device.HasNullDescriptor() ||
        !device.IsFloat16Supported()) {
        if (wanted)
            Eden::Report("framegen",
                         ("device features: vulkanMemoryModel=" +
                          std::to_string(device.IsVulkanMemoryModelSupported()) + " nullDescriptor=" +
                          std::to_string(device.HasNullDescriptor()) + " float16=" +
                          std::to_string(device.IsFloat16Supported()) +
                          " -- all are required, and dev-settings.txt null_descriptor=off turns "
                          "the second one off").c_str());
        return;
    }"""),
    ("""    VideoCore::FrameGen::ShaderModules code;
    if (VideoCore::FrameGen::LoadShaderModules(code) != VideoCore::FrameGen::LosslessStatus::Ok) {
        return;
    }""",
     """    VideoCore::FrameGen::ShaderModules code;
    const VideoCore::FrameGen::LosslessStatus status = VideoCore::FrameGen::LoadShaderModules(code);
    if (status != VideoCore::FrameGen::LosslessStatus::Ok) {
        if (wanted)
            Eden::Report("framegen",
                         ("Lossless.dll " + VideoCore::FrameGen::GetLosslessDllPath().string() +
                          " status=" + std::to_string(static_cast<u32>(status)) +
                          " (0 ok, 1 not installed, 2 unreadable, 3 not a PE, 4 no shaders in it, "
                          "5 translation failed, 6 cache unusable)").c_str());
        return;
    }"""),
    ("""    valid = true;""",
     """    valid = true;
    if (wanted)
        Eden::Report("framegen", ("shaders ready: " + std::to_string(code.size()) + " modules").c_str());"""),
])
# Two members, so that "frames are being generated" and "this image cannot take them" are said once
# per session rather than once per process or once per frame: this object is built per renderer,
# and the renderer is built per game session.
adapt('src/video_core/renderer_vulkan/present/frame_gen.h',
      'include/video_core/renderer_vulkan/present/frame_gen.h', [
    ('    bool dumped{};', '    bool dumped{};\n    bool generation_reported{};\n    bool storage_reported{};'),
])
adapt('src/video_core/renderer_vulkan/present/frame_gen.cpp', 'vulkan_frame_gen.cpp', [
    ('#include "video_core/vulkan_common/vulkan_device.h"',
     '#include "video_core/vulkan_common/vulkan_device.h"\n#include "diagnostics.h"'),
    ("""    if (!shaders->IsValid()) {
        unavailable = true;
        return;
    }""",
     """    if (!shaders->IsValid()) {
        Eden::Report("framegen", "LsfgShaders is not valid; see the lines above");
        unavailable = true;
        return;
    }"""),
    ("""    if (!frame->storage_view) {
        warm_streak = 0;
        return;
    }""",
     """    if (!frame->storage_view) {
        if (!storage_reported) {
            storage_reported = true;
            Eden::Report("framegen",
                         "the frame image has no storage view: the swapchain format lacks "
                         "VK_FORMAT_FEATURE_STORAGE_IMAGE_BIT, so frames cannot be generated");
        }
        warm_streak = 0;
        return;
    }"""),
    # The gates above only say why it is not running; this says that it is.
    ("""    generated = warm && warm_streak >= LSFG_RECURRENCE_FRAMES && plan.generations > 0;""",
     """    generated = warm && warm_streak >= LSFG_RECURRENCE_FRAMES && plan.generations > 0;
    if (generated && !generation_reported) {
        generation_reported = true;
        Eden::Report("framegen",
                     ("generating " + std::to_string(plan.generations) +
                      " extra frame(s) per guest frame").c_str());
    }"""),
])
# Split the dispatch into its three phases (Tegra::Control::Scheduler::Push): the channel lock,
# queueing the submit list, and executing the guest's methods. The dispatch timer wraps the whole
# call from gpu_thread.cpp, so these say which of the three it is spent in.
adapt('src/video_core/control/scheduler.cpp', 'control_scheduler.cpp', [
    ('#include <memory>', '#include <memory>\n#include "performance.h"'),
    ('        std::unique_lock lk(scheduling_guard);\n'
     '        auto it = channels.find(channel);\n'
     '        ASSERT(it != channels.end());\n'
     '        channel_state = it->second;\n'
     '        gpu.BindChannel(channel_state->bind_id);\n'
     '    }\n'
     '    // Process commands outside the lock to reduce contention.\n'
     '    // Multiple channels can prepare their commands in parallel.\n'
     '    channel_state->payload->dma_pusher.Push(std::move(entries));\n'
     '    channel_state->payload->dma_pusher.DispatchCalls();',
     '        const ::Eden::Performance::Timer sched_lock_timer(::Eden::Performance::gpu_sched_lock);\n'
     '        std::unique_lock lk(scheduling_guard);\n'
     '        auto it = channels.find(channel);\n'
     '        ASSERT(it != channels.end());\n'
     '        channel_state = it->second;\n'
     '        gpu.BindChannel(channel_state->bind_id);\n'
     '    }\n'
     '    // Process commands outside the lock to reduce contention.\n'
     '    // Multiple channels can prepare their commands in parallel.\n'
     '    {\n'
     '        const ::Eden::Performance::Timer dma_push_timer(::Eden::Performance::gpu_dma_push);\n'
     '        channel_state->payload->dma_pusher.Push(std::move(entries));\n'
     '    }\n'
     '    {\n'
     '        const ::Eden::Performance::Timer dma_dispatch_timer(::Eden::Performance::gpu_dma_dispatch);\n'
     '        channel_state->payload->dma_pusher.DispatchCalls();\n'
     '    }'),
])
shader_header = '#pragma once\n#include <cstdint>\n'
for stage in ('vert', 'frag'):
    binary = output / f'vulkan_hud.{stage}.spv'
    subprocess.run(['glslangValidator', '-V', '--target-env', 'vulkan1.0',
                    '-o', str(binary), str(port / f'vulkan_hud.{stage}')], check=True)
    subprocess.run(['spirv-val', '--target-env', 'vulkan1.0', str(binary)], check=True)
    data = binary.read_bytes()
    words = struct.unpack('<' + 'I' * (len(data) // 4), data)
    shader_header += f'inline constexpr uint32_t EDEN_HUD_{stage.upper()}_SPV[] = {{\n'
    shader_header += ','.join(hex(word) for word in words) + '\n};\n'
path = output / 'vulkan_hud_shaders.h'
if not path.exists() or path.read_text() != shader_header:
    path.write_text(shader_header)
