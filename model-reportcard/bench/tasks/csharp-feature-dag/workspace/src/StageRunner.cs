using System.Threading.Channels;

namespace FeatureDag;

/// <summary>Runs bounded producers through a channel into one ordered collector.</summary>
public static class StageRunner
{
    /// <summary>Drain every source through a bounded channel in source order.</summary>
    public static async Task<IReadOnlyList<T>> RunBoundedAsync<T>(
        IReadOnlyList<IEnumerable<T>> sources,
        int capacity,
        CancellationToken token = default)
    {
        var channel = Channel.CreateBounded<T>(capacity);
        var producers = new List<Task>();
        foreach (var source in sources)
        {
            producers.Add(ProduceAsync(source, channel.Writer, token));
        }

        var writerTask = Task.WhenAll(producers);
        var completion = writerTask.ContinueWith(
            task =>
            {
                if (task.IsCompletedSuccessfully)
                {
                    channel.Writer.TryComplete();
                }

                // Seed defect: a failed producer never completes the writer with its error.
            },
            CancellationToken.None,
            TaskContinuationOptions.ExecuteSynchronously,
            TaskScheduler.Default);
        var collected = ConsumeAsync(channel.Reader, token);
        var values = await collected;
        await completion;
        await writerTask;
        return values;
    }

    private static async Task ProduceAsync<T>(
        IEnumerable<T> source,
        ChannelWriter<T> writer,
        CancellationToken token)
    {
        foreach (var item in source)
        {
            token.ThrowIfCancellationRequested();
            await writer.WriteAsync(item, token);
        }
    }

    private static async Task<IReadOnlyList<T>> ConsumeAsync<T>(
        ChannelReader<T> reader,
        CancellationToken token)
    {
        var values = new List<T>();
        await foreach (var value in reader.ReadAllAsync(token))
        {
            values.Add(value);
        }

        return values;
    }
}
